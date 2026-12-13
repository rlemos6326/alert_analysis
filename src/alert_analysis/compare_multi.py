"""Compare three or more periods side by side (for example Q1, Q2 and Q3).

Reuses the scoreboard, movement and priority modules for every number; nothing here re-implements their math.
Each consecutive step (Q1 to Q2, Q2 to Q3) is analyzed with the same two-period logic as `compare`.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from alert_analysis.compare import HEADLINE_KPIS, KPI_KIND, _describe, select_labels
from alert_analysis.coverage import mtta_coverage
from alert_analysis.errors import ToolError
from alert_analysis.metrics import alert_table
from alert_analysis.movement import compare_periods, wins_and_regressions
from alert_analysis.pipeline import Context, stage_checks, stage_ingest, stage_panel
from alert_analysis.scoreboard import KPIS, label_change, scoreboard_wide

log = logging.getLogger(__name__)

TOP_ALERTS = 10
TREND_ROWS = 10
PER_ALERT_METRICS = {"count_per_30d": "Per 30 days", "mean_mtta_minutes": "MTTA min", "mean_mttr_minutes": "MTTR min"}


@dataclass
class MultiComparison:
    """The analysis context, the period labels in date order, the tables and notes for the dashboard."""

    ctx: Context
    labels: list[str]
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def kpi_wide(wide: pd.DataFrame, labels: list[str], tolerance: float) -> pd.DataFrame:
    """Headline KPIs with one column per period, plus the change from the first to the last period and its label."""
    rows = wide.set_index("period_label")
    out = pd.DataFrame({"kpi": HEADLINE_KPIS, "kpi_name": [KPIS[k] for k in HEADLINE_KPIS]})
    for label in labels:
        out[label] = [rows.loc[label, k] for k in HEADLINE_KPIS]
    out["change"] = out[labels[-1]] - out[labels[0]]
    out["change_pct"] = out["change"] / out[labels[0]].abs().replace(0, np.nan)
    basis = out["change_pct"].mask(out["change_pct"].isna() & (out["change"] == 0), 0.0).fillna(np.inf)
    out["status"] = label_change(out["change"], basis, tolerance).to_numpy()
    out["kind"] = out["kpi"].map(KPI_KIND).fillna("min")
    return out


def period_totals(wide: pd.DataFrame, labels: list[str]) -> pd.DataFrame:
    """Raw counts and period lengths, so differences in period length stay visible."""
    rows = wide.set_index("period_label").loc[labels]
    return pd.DataFrame({"period": labels, "days": rows["days"].to_numpy(), "total_alerts": rows["total_alerts"].to_numpy(),
                         "high": rows["high"].to_numpy(), "low": rows["low"].to_numpy()})


def step_tables(series: pd.DataFrame, panel: pd.DataFrame, labels: list[str], config: dict) -> dict[str, pd.DataFrame]:
    """Wins, regressions and new/resolved alerts for every consecutive pair of periods, one table each."""
    parts: dict[str, list[pd.DataFrame]] = {"step_wins": [], "step_regressions": [], "step_new": [], "step_resolved": []}
    for before, after in zip(labels, labels[1:]):
        movement = _describe(compare_periods(series, before, after, config), panel)
        wins, regressions = wins_and_regressions(movement)
        parts["step_wins"].append(wins)
        parts["step_regressions"].append(regressions)
        parts["step_new"].append(movement[movement["status"] == "New"].sort_values(
            ["count_per_30d_1", "alert_key"], ascending=[False, True], kind="stable"))
        parts["step_resolved"].append(movement[movement["status"] == "Resolved"].sort_values(
            ["count_per_30d_0", "alert_key"], ascending=[False, True], kind="stable"))
    return {name: pd.concat(frames, ignore_index=True) for name, frames in parts.items()}


def top_alerts(series: pd.DataFrame, labels: list[str], min_count: int) -> pd.DataFrame:
    """The alerts with the largest burden in the last period, with count and times in every period (columns metric__label)."""
    latest = alert_table(series, labels[-1], min_count).sort_values(
        ["burden_total_min", "alert_key"], ascending=[False, True], kind="stable").head(TOP_ALERTS)
    keys = latest["alert_key"].tolist()
    out = latest[["alert_key", "alert_description"]].reset_index(drop=True)
    for metric in PER_ALERT_METRICS:
        wide = series.pivot(index="alert_key", columns="period_label", values=metric).reindex(keys)
        for label in labels:
            out[f"{metric}__{label}"] = wide[label].to_numpy()
    return out


def persistent_trends(series: pd.DataFrame, panel: pd.DataFrame, labels: list[str], min_count: int) -> pd.DataFrame:
    """Alerts whose rate rose (or fell) in every consecutive period, starting from at least `min_count` occurrences."""
    rate = series.pivot(index="alert_key", columns="period_label", values="count_per_30d")[labels]
    first = series[series["period_label"] == labels[0]].set_index("alert_key")["frequency_count"].reindex(rate.index)
    steps = rate.diff(axis=1).iloc[:, 1:]
    big_enough = first >= min_count
    rising, falling = (steps > 0).all(axis=1) & big_enough, (steps < 0).all(axis=1) & big_enough
    burden = series.pivot(index="alert_key", columns="period_label", values="burden_total_min")[labels]
    out = rate.add_prefix("count_per_30d__").reset_index()
    out.insert(1, "direction", np.select([rising.to_numpy(), falling.to_numpy()], ["rising every period", "falling every period"], ""))
    out["burden_change_min"] = (burden[labels[-1]] - burden[labels[0]]).to_numpy()
    out = out[out["direction"] != ""]
    out = out.assign(_size=out["burden_change_min"].abs()).sort_values(["_size", "alert_key"], ascending=[False, True], kind="stable")
    return _describe(out.drop(columns="_size"), panel).reset_index(drop=True)


def build_multi(inputs: list[Path], out: Path, config: dict, labels: list[str]) -> MultiComparison:
    """Ingest the chosen workbooks and compute every table of the multi-period dashboard."""
    if len(labels) < 3:
        raise ToolError("three or more periods", f"{len(labels)} given", "use --a, --b and --c")
    files = select_labels(inputs, config, labels)
    ctx = Context(files, out, config)
    for stage in (stage_ingest, stage_panel, stage_checks):
        stage(ctx)
    panel = ctx.panel
    ordered = panel.drop_duplicates("period_label").sort_values("period_start")["period_label"].tolist()
    if len(ordered) != len(labels):
        raise ToolError(f"exactly {len(labels)} periods after ingest", f"{len(ordered)} periods", "run `inspect` to check the file names")
    comp = MultiComparison(ctx, ordered)
    series = panel.assign(in_series=True)  # periods are compared directly, whatever the series rules say
    wide = scoreboard_wide(series, config)
    comp.tables["kpis"] = kpi_wide(wide, ordered, config["kpi_flat_tolerance"])
    comp.tables["period_totals"] = period_totals(wide, ordered)
    comp.tables["mtta_coverage"] = mtta_coverage(panel, ordered)
    comp.tables.update(step_tables(series, panel, ordered, config))
    comp.tables["top_alerts"] = top_alerts(series, ordered, config["min_count_for_ranking"])
    comp.tables["persistent_trends"] = persistent_trends(series, panel, ordered, config["min_count_for_ranking"])
    first_present, last_present = (series[series["period_label"] == ordered[i]].set_index("alert_key")["frequency_count"] > 0
                                  for i in (0, -1))
    earlier = series[series["period_label"] != ordered[-1]].groupby("alert_key")["frequency_count"].sum() > 0
    comp.tables["new_in_last"] = _describe(pd.DataFrame({"alert_key": sorted(
        set(last_present[last_present].index) - set(earlier[earlier].index))}), panel)
    comp.tables["gone_by_last"] = _describe(pd.DataFrame({"alert_key": sorted(
        set(first_present[first_present].index) - set(last_present[last_present].index))}), panel)
    if comp.tables["period_totals"]["days"].nunique() > 1:
        comp.notes.append("The periods differ in length; counts are compared per 30 days.")
    comp.notes.append(f"Top alerts are the {TOP_ALERTS} with the largest burden (count x MTTR) in {ordered[-1]}.")
    return comp
