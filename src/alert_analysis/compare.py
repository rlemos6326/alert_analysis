"""Compare two periods (for example Q1 and Q2): file selection, KPI table and the management tables.

Reuses the scoreboard, movement, decomposition and priority modules; nothing here re-implements their math.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from alert_analysis.decompose import check_identities, count_decomposition, time_decomposition
from alert_analysis.coverage import mtta_coverage
from alert_analysis.errors import ToolError
from alert_analysis.ingest import discover
from alert_analysis.metrics import alert_table
from alert_analysis.movement import compare_periods, wins_and_regressions
from alert_analysis.pipeline import Context, stage_checks, stage_ingest, stage_panel
from alert_analysis.priority import priority_scores
from alert_analysis.quality import DataQuality
from alert_analysis.scoreboard import KPIS, label_change, scoreboard_wide
from alert_analysis.synthetic import PREFIX as SYNTHETIC_PREFIX

log = logging.getLogger(__name__)

# (key in the scoreboard, kind used for formatting); lower is better for every KPI
HEADLINE_KPIS = ["alerts_per_30d", "high_per_30d", "low_per_30d", "weighted_mtta_minutes", "weighted_mttr_minutes",
                 "weighted_e2e_minutes", "high_share", "distinct_alerts"]
KPI_KIND = {"high_share": "pct", "distinct_alerts": "int", "alerts_per_30d": "int", "high_per_30d": "int",
            "low_per_30d": "int"}
NOTABLE = 5
TOP_PRIORITY = 10


@dataclass
class Comparison:
    """Everything the dashboard needs: the analysis context, the two labels, tables and notes."""

    ctx: Context
    before: str
    after: str
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _norm(label: str) -> str:
    return label.strip().lower().replace(" ", "_")


def select_files(inputs: list[Path], config: dict, before: str, after: str) -> list[Path]:
    """Find the one workbook for each of two period labels; refuse unknown, equal or overlapping periods."""
    return select_labels(inputs, config, [before, after])


def select_labels(inputs: list[Path], config: dict, labels: list[str]) -> list[Path]:
    """Find the one workbook for each requested period label, in date order; refuse unknown, repeated or overlapping periods."""
    if len({_norm(label) for label in labels}) != len(labels):
        raise ToolError("different periods to compare", "the same period twice", "use e.g. --a Q1_2026 --b Q2_2026")
    prefixes = list(dict.fromkeys([config["file_prefix"], SYNTHETIC_PREFIX]))
    found, last_error = [], None
    for prefix in prefixes:
        try:
            found, _ = discover(inputs, {**config, "file_prefix": prefix}, DataQuality())
        except ToolError as error:
            last_error = error
            continue
        config["file_prefix"] = prefix
        break
    if not found:
        raise last_error
    by_label: dict[str, list[tuple[Path, object]]] = {}
    for path, period in found:
        by_label.setdefault(_norm(period.label), []).append((path, period))
    chosen = []
    for wanted in labels:
        hits = by_label.get(_norm(wanted), [])
        if len(hits) != 1:
            raise ToolError(f"exactly one workbook for period '{wanted}'", f"{len(hits)} found; periods available: "
                            f"{sorted(p.label for _, p in found)}", "check --a, --b and --c, or the file names in the input folder")
        chosen.append(hits[0])
    for i, (_, first) in enumerate(chosen):
        for _, second in chosen[i + 1:]:
            if first.overlaps(second):
                raise ToolError("periods that do not overlap", f"{first.label} and {second.label} share dates",
                                "compare distinct periods; summing overlapping dates would double count")
    return [path for path, _ in sorted(chosen, key=lambda item: item[1].start)]


def kpi_table(wide: pd.DataFrame, before: str, after: str, tolerance: float) -> pd.DataFrame:
    """Headline KPIs for both periods with the change, relative change and an improving/worsening/flat label."""
    rows = wide.set_index("period_label")
    out = pd.DataFrame({"kpi": HEADLINE_KPIS, "kpi_name": [KPIS[k] for k in HEADLINE_KPIS]})
    out["before"] = [rows.loc[before, k] for k in HEADLINE_KPIS]
    out["after"] = [rows.loc[after, k] for k in HEADLINE_KPIS]
    out["change"] = out["after"] - out["before"]
    out["change_pct"] = out["change"] / out["before"].abs().replace(0, np.nan)
    basis = out["change_pct"].mask(out["change_pct"].isna() & (out["change"] == 0), 0.0).fillna(np.inf)
    out["status"] = label_change(out["change"], basis, tolerance).to_numpy()
    out["kind"] = out["kpi"].map(KPI_KIND).fillna("min")
    out.insert(2, "from_period", before)
    out.insert(3, "to_period", after)
    return out


def raw_totals(wide: pd.DataFrame, before: str, after: str) -> pd.DataFrame:
    """Raw counts and period lengths, so differences in period length stay visible."""
    rows = wide.set_index("period_label").loc[[before, after]]
    return pd.DataFrame({"period": [before, after], "days": rows["days"].to_numpy(),
                         "total_alerts": rows["total_alerts"].to_numpy(), "high": rows["high"].to_numpy(),
                         "low": rows["low"].to_numpy()})


def _describe(df: pd.DataFrame, panel: pd.DataFrame) -> pd.DataFrame:
    names = panel.drop_duplicates("alert_key").set_index("alert_key")["alert_description"]
    out = df.copy()
    out.insert(1, "alert_description", out["alert_key"].map(names))
    return out


def build_comparison(inputs: list[Path], out: Path, config: dict, before: str, after: str) -> Comparison:
    """Ingest the two chosen workbooks and compute every table of the dashboard."""
    files = select_files(inputs, config, before, after)
    ctx = Context(files, out, config)
    for stage in (stage_ingest, stage_panel, stage_checks):
        stage(ctx)
    labels = ctx.panel.drop_duplicates("period_label").sort_values("period_start")["period_label"].tolist()
    if len(labels) != 2:
        raise ToolError("exactly 2 periods after ingest", f"{len(labels)} periods", "run `inspect` to check the file names")
    a, b = labels
    comp = Comparison(ctx, a, b)
    cfg, panel = config, ctx.panel
    series = panel.assign(in_series=True)  # both periods are compared directly, whatever the series rules say
    wide = scoreboard_wide(series, cfg)
    comp.tables["kpis"] = kpi_table(wide, a, b, cfg["kpi_flat_tolerance"])
    comp.tables["period_totals"] = raw_totals(wide, a, b)
    comp.tables["mtta_coverage"] = mtta_coverage(panel, [a, b])
    movement = compare_periods(series, a, b, cfg)
    wins, regressions = wins_and_regressions(movement)
    comp.tables["movement"] = _describe(movement, panel)
    comp.tables["regressions"] = _describe(regressions, panel)
    comp.tables["wins"] = _describe(wins, panel)
    comp.tables["new_alerts"] = _describe(movement[movement["status"] == "New"].sort_values(
        ["count_per_30d_1", "alert_key"], ascending=[False, True], kind="stable"), panel)
    comp.tables["resolved_alerts"] = _describe(movement[movement["status"] == "Resolved"].sort_values(
        ["count_per_30d_0", "alert_key"], ascending=[False, True], kind="stable"), panel)
    comp.tables["count_decomposition"] = count_decomposition(series, a, b)
    comp.tables["time_decomposition"], comp.tables["time_contributions"] = time_decomposition(series, a, b)
    gap = check_identities(comp.tables["count_decomposition"], comp.tables["time_decomposition"])
    log.info("Decomposition identities hold to %.1e", gap)
    alerts = alert_table(series, b, cfg["min_count_for_ranking"])
    comp.tables["priority"] = priority_scores(series, alerts, None, cfg["priority_weights"]).head(TOP_PRIORITY)
    if comp.tables["period_totals"]["days"].nunique() > 1:
        comp.notes.append("The periods differ in length; counts are compared per 30 days.")
    comp.notes.append("Priority ranks the alerts of the later period only: with two periods there is no trend component.")
    return comp
