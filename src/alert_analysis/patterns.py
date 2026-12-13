"""Per-period patterns and correlations across alerts, and how they shift between consecutive periods (two or more).

Every number in the findings is computed here. Patterns are described, never explained: a correlation across
alerts is an observation, not a cause. Spearman rank correlation is used because counts and times are skewed.
"""

import logging
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from alert_analysis.compare import select_labels
from alert_analysis.errors import ToolError
from alert_analysis.ingest import discover, input_folder
from alert_analysis.metrics import gini
from alert_analysis.ml_families import assign_families
from alert_analysis.pipeline import Context, stage_checks, stage_ingest, stage_panel
from alert_analysis.quality import DataQuality
from alert_analysis.synthetic import PREFIX as SYNTHETIC_PREFIX

log = logging.getLogger(__name__)

VARIABLES = {
    "frequency_count": "alert count",
    "mean_mtta_minutes": "MTTA",
    "mean_mttr_minutes": "MTTR",
    "repair_minutes": "repair time (MTTR - MTTA)",
    "high_share": "HIGH share",
}
# MTTR includes MTTA and repair = MTTR - MTTA, so these three move together by definition.
OVERLAPPING = {"mean_mtta_minutes", "mean_mttr_minutes", "repair_minutes"}
MIN_ALERTS = 8          # fewer alerts than this: no correlation is reported
MIN_ABS_RHO = 0.4       # smaller correlations are not called a pattern
ALPHA = 0.05
SHIFT_MIN = 0.3         # change in rho between periods worth mentioning
TOP_N = 10


@dataclass
class Patterns:
    """Everything the pattern report and charts need."""

    ctx: Context
    periods: list[str]
    frames: dict[str, pd.DataFrame] = field(default_factory=dict)
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    findings: dict[str, list[str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    combined: dict[str, float] = field(default_factory=dict)
    pairs: list[tuple[str, str]] = field(default_factory=list)  # consecutive periods that were compared


def period_frame(panel: pd.DataFrame, label: str) -> pd.DataFrame:
    """Alerts that fired in one period with the analysis variables; repair time is never negative."""
    df = panel[(panel["period_label"] == label) & (panel["frequency_count"] > 0)].copy()
    repair = df["mean_mttr_minutes"] - df["mean_mtta_minutes"]
    df["repair_minutes"] = repair.where(repair >= 0)
    df["burden_mttr_min"] = df["frequency_count"] * df["mean_mttr_minutes"]
    return df.sort_values(["frequency_count", "alert_key"], ascending=[False, True], kind="stable").reset_index(drop=True)


def correlation_table(frame: pd.DataFrame, label: str, min_count: int) -> pd.DataFrame:
    """Spearman rho for every pair of variables over alerts with at least `min_count` occurrences."""
    eligible = frame[frame["frequency_count"] >= min_count]
    rows = []
    for x, y in combinations(VARIABLES, 2):
        pair = eligible[[x, y]].dropna()
        n, rho, p = len(pair), np.nan, np.nan
        if n >= MIN_ALERTS and pair[x].nunique() > 1 and pair[y].nunique() > 1:
            result = spearmanr(pair[x], pair[y])
            rho, p = float(result.statistic), float(result.pvalue)
        rows.append({"period": label, "var_x": x, "var_y": y, "n_alerts": n, "rho": rho, "p_value": p,
                     "by_definition": x in OVERLAPPING and y in OVERLAPPING})
    out = pd.DataFrame(rows)
    out["pattern"] = (~out["by_definition"]) & (out["rho"].abs() >= MIN_ABS_RHO) & (out["p_value"] < ALPHA)
    out["strength"] = pd.cut(out["rho"].abs(), [0, 0.2, 0.4, 0.6, 0.8, 1.0001], right=False,
                             labels=["negligible", "weak", "moderate", "strong", "very strong"]).astype("string")
    return out


def concentration(frame: pd.DataFrame, top_n: int, levels: list[float]) -> dict[str, float]:
    """Share of all alerts held by the top alerts, alerts needed to reach each Pareto level, and the Gini."""
    counts = frame["frequency_count"].sort_values(ascending=False).to_numpy(dtype="float64")
    total = counts.sum()
    cum = np.cumsum(counts) / total if total else counts
    out = {"alerts_fired": float(len(counts)), "total_alerts": float(total),
           "top_n_share": float(cum[min(top_n, len(cum)) - 1]) if len(cum) else np.nan,
           "gini": gini(frame["frequency_count"])}
    for level in levels:
        out[f"alerts_for_{int(level * 100)}pct"] = float(np.searchsorted(cum, level - 1e-12) + 1) if len(cum) else np.nan
    return out


def double_trouble(frame: pd.DataFrame, min_count: int) -> pd.DataFrame:
    """Alerts above the median on both count and MTTR (among alerts above the min count), largest burden first."""
    eligible = frame[(frame["frequency_count"] >= min_count)].dropna(subset=["mean_mttr_minutes"])
    if eligible.empty:
        return eligible.iloc[0:0]
    hit = (eligible["frequency_count"] > eligible["frequency_count"].median()) & (
        eligible["mean_mttr_minutes"] > eligible["mean_mttr_minutes"].median())
    cols = ["alert_key", "alert_description", "frequency_count", "mean_mtta_minutes", "mean_mttr_minutes", "high_share",
            "burden_mttr_min"]
    return eligible.loc[hit, cols].sort_values(["burden_mttr_min", "alert_key"], ascending=[False, True], kind="stable")


def bubble_key(frame: pd.DataFrame, min_count: int) -> pd.DataFrame:
    """The alerts drawn in the scatter chart, numbered by burden (count x MTTR), largest first."""
    df = frame[(frame["frequency_count"] >= min_count)].dropna(subset=["mean_mttr_minutes"])
    df = df[df["mean_mttr_minutes"] > 0].sort_values(["burden_mttr_min", "alert_key"], ascending=[False, True], kind="stable")
    out = df[["alert_description", "frequency_count", "mean_mttr_minutes", "high_share", "burden_mttr_min"]].reset_index(drop=True)
    out.insert(0, "bubble", np.arange(1, len(out) + 1))
    return out


def combine_periods(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per alert across non-overlapping periods: counts summed, MTTA/MTTR weighted by count, HIGH share pooled."""
    df = pd.concat([f.assign(period=k) for k, f in frames.items()], ignore_index=True)
    for col in ("mean_mtta_minutes", "mean_mttr_minutes"):
        known = df[col].notna()
        df[f"{col}_w"] = (df[col] * df["frequency_count"]).where(known)
        df[f"{col}_n"] = df["frequency_count"].where(known)
    g = df.groupby("alert_key", sort=True)
    out = pd.DataFrame({
        "alert_description": g["alert_description"].last(),
        "frequency_count": g["frequency_count"].sum(),
        "periods_present": g["period"].apply(lambda s: ", ".join(s)),
        "high": g["high"].sum(min_count=1), "total_alerts": g["total_alerts"].sum(min_count=1),
    })
    for col in ("mean_mtta_minutes", "mean_mttr_minutes"):
        out[col] = (g[f"{col}_w"].sum(min_count=1) / g[f"{col}_n"].sum(min_count=1)).where(g[f"{col}_n"].sum(min_count=1) > 0)
    out["high_share"] = out["high"] / out["total_alerts"].replace(0, np.nan)
    out["burden_mttr_min"] = out["frequency_count"] * out["mean_mttr_minutes"]
    return out.drop(columns=["high", "total_alerts"]).reset_index()


def upper_right(combined: pd.DataFrame, frames: dict[str, pd.DataFrame], min_count: int) -> tuple[pd.DataFrame, float, float]:
    """Alerts above the median count and median MTTR (medians over alerts with at least min_count), with per-period flags."""
    eligible = combined[combined["frequency_count"] >= min_count].dropna(subset=["mean_mttr_minutes"])
    cut_count, cut_mttr = float(eligible["frequency_count"].median()), float(eligible["mean_mttr_minutes"].median())
    hit = eligible[(eligible["frequency_count"] > cut_count) & (eligible["mean_mttr_minutes"] > cut_mttr)]
    out = hit.sort_values(["burden_mttr_min", "alert_key"], ascending=[False, True], kind="stable").reset_index(drop=True)
    for label, frame in frames.items():
        out[f"count_{label}"] = out["alert_key"].map(frame.set_index("alert_key")["frequency_count"]).fillna(0)
        out[f"mttr_{label}"] = out["alert_key"].map(frame.set_index("alert_key")["mean_mttr_minutes"])
    out.insert(0, "rank", np.arange(1, len(out) + 1))
    return out, cut_count, cut_mttr


def family_table(frame: pd.DataFrame, families: pd.DataFrame, label: str) -> pd.DataFrame:
    """Per alert family: alerts, count, share of all alerts and count-weighted MTTA/MTTR."""
    df = frame.merge(families[["alert_key", "family"]], on="alert_key", how="left")
    total = df["frequency_count"].sum()
    rows = []
    for family, g in df.groupby("family", sort=True):
        w = g["frequency_count"]
        known = g["mean_mttr_minutes"].notna()
        rows.append({
            "period": label, "family": family, "alerts": len(g), "total_alerts": float(w.sum()),
            "share": float(w.sum() / total) if total else np.nan,
            "weighted_mtta_minutes": _wmean(g["mean_mtta_minutes"], w),
            "weighted_mttr_minutes": _wmean(g["mean_mttr_minutes"], w),
            "mttr_known_alerts": int(known.sum()),
        })
    out = pd.DataFrame(rows)
    return out.sort_values(["total_alerts", "family"], ascending=[False, True], kind="stable").reset_index(drop=True)


def _wmean(values: pd.Series, weights: pd.Series) -> float:
    known = values.notna()
    total = weights[known].sum()
    return float((values[known] * weights[known]).sum() / total) if total > 0 else np.nan


def shift_table(first: pd.DataFrame, second: pd.DataFrame) -> pd.DataFrame:
    """Correlation of each pair in both periods and the change; only pairs not tied by definition."""
    keys = ["var_x", "var_y"]
    a = first[~first["by_definition"]][keys + ["n_alerts", "rho"]]
    b = second[~second["by_definition"]][keys + ["n_alerts", "rho"]]
    out = a.merge(b, on=keys, suffixes=("_a", "_b"))
    out["delta_rho"] = out["rho_b"] - out["rho_a"]
    out["shifted"] = out["delta_rho"].abs() >= SHIFT_MIN
    return out


def persistence(first: pd.DataFrame, second: pd.DataFrame, min_count: int) -> dict[str, float]:
    """For alerts in both periods: rank agreement of their counts and of their MTTR."""
    both = first.merge(second, on="alert_key", suffixes=("_a", "_b"))
    both = both[(both["frequency_count_a"] >= min_count) & (both["frequency_count_b"] >= min_count)]
    out = {"alerts_in_both": float(len(both)), "count_rho": np.nan, "mttr_rho": np.nan}
    if len(both) >= MIN_ALERTS:
        if both["frequency_count_a"].nunique() > 1 and both["frequency_count_b"].nunique() > 1:
            out["count_rho"] = float(spearmanr(both["frequency_count_a"], both["frequency_count_b"]).statistic)
        pair = both[["mean_mttr_minutes_a", "mean_mttr_minutes_b"]].dropna()
        if len(pair) >= MIN_ALERTS and pair.nunique().min() > 1:
            out["mttr_rho"] = float(spearmanr(pair.iloc[:, 0], pair.iloc[:, 1]).statistic)
    return out


def _name(var: str) -> str:
    return VARIABLES[var]


def _pair_sentence(row: pd.Series) -> str:
    direction = "higher" if row["rho"] > 0 else "lower"
    return (f"Alerts with a higher {_name(row['var_x'])} tend to have a {direction} {_name(row['var_y'])} "
            f"(Spearman rho {row['rho']:+.2f}, {row['strength']}, p {_p(row['p_value'])}, {row['n_alerts']} alerts).")


def _p(value: float) -> str:
    return "< 0.001" if value < 0.001 else f"= {value:.3f}"


def period_findings(label: str, corr: pd.DataFrame, conc: dict[str, float], trouble: pd.DataFrame,
                    fam: pd.DataFrame, min_count: int, top_n: int) -> list[str]:
    """Plain-language findings for one period, all generated from the tables."""
    out = []
    reported = corr[corr["pattern"]].sort_values("rho", key=lambda s: -s.abs(), kind="stable")
    for _, row in reported.iterrows():
        out.append(_pair_sentence(row))
    testable = corr[~corr["by_definition"] & corr["rho"].notna()]
    if testable.empty:
        out.append(f"Fewer than {MIN_ALERTS} alerts fired at least {min_count} times in {label}: no correlation is reported.")
    elif reported.empty:
        out.append(f"No correlation between alert count, response times and HIGH share reaches |rho| >= {MIN_ABS_RHO} "
                   f"with p < {ALPHA} across {int(testable['n_alerts'].max())} alerts.")
    out.append(f"The top {top_n} alerts account for {conc['top_n_share']:.0%} of all {conc['total_alerts']:,.0f} alerts; "
               f"{conc['alerts_for_80pct']:.0f} of {conc['alerts_fired']:.0f} alerts that fired make up 80% (Gini {conc['gini']:.2f}).")
    if len(trouble):
        out.append(f"{len(trouble)} alerts are above the median on both count and MTTR; the largest is "
                   f"'{trouble.iloc[0]['alert_description']}' with {trouble.iloc[0]['frequency_count']:,.0f} alerts and "
                   f"MTTR {trouble.iloc[0]['mean_mttr_minutes']:,.0f} min.")
    if len(fam):
        top = fam.iloc[0]
        out.append(f"The largest alert family is '{top['family']}': {top['alerts']} alerts, {top['share']:.0%} of volume"
                   + (f", weighted MTTR {top['weighted_mttr_minutes']:,.0f} min." if pd.notna(top["weighted_mttr_minutes"]) else "."))
    return out


def shift_findings(first: str, second: str, shifts: pd.DataFrame, persist: dict[str, float],
                   trouble_a: pd.DataFrame, trouble_b: pd.DataFrame) -> list[str]:
    """Findings that compare the two periods."""
    out = []
    for _, row in shifts[shifts["shifted"]].iterrows():
        out.append(f"The link between {_name(row['var_x'])} and {_name(row['var_y'])} changed from rho {row['rho_a']:+.2f} "
                   f"in {first} to {row['rho_b']:+.2f} in {second}.")
    if not shifts["shifted"].any():
        out.append(f"No relationship between variables changed by more than {SHIFT_MIN} in rho from {first} to {second}.")
    if pd.notna(persist["count_rho"]):
        out.append(f"{persist['alerts_in_both']:.0f} alerts fire often enough in both periods; their count ranking agrees "
                   f"with rho {persist['count_rho']:+.2f}" + (f" and their MTTR ranking with rho {persist['mttr_rho']:+.2f}."
                                                              if pd.notna(persist["mttr_rho"]) else "."))
    both = set(trouble_a["alert_key"]) & set(trouble_b["alert_key"])
    out.append(f"{len(both)} alerts are above the median on both count and MTTR in both periods "
               f"({len(trouble_a)} in {first}, {len(trouble_b)} in {second}).")
    return out


def pair_keys(first: str, second: str, many: bool) -> tuple[str, str]:
    """(findings key, table key) for the comparison of two consecutive periods; the plain names when only two periods exist."""
    if not many:
        return "comparison", "correlation_shift"
    return f"comparison {first} to {second}", f"shift_{first}_to_{second}"[:31]


def correlation_trend(corr: dict[str, pd.DataFrame], labels: list[str]) -> pd.DataFrame:
    """Spearman rho of each non-definitional pair in every period, with the range over the periods."""
    keys = ["var_x", "var_y"]
    out = None
    for label in labels:
        part = corr[label]
        part = part[~part["by_definition"]][keys + ["rho"]].rename(columns={"rho": f"rho_{label}"})
        out = part if out is None else out.merge(part, on=keys, how="outer")
    cols = [f"rho_{label}" for label in labels]
    out["rho_range"] = out[cols].max(axis=1) - out[cols].min(axis=1)
    out["moved"] = out["rho_range"] >= SHIFT_MIN
    out["periods_with_rho"] = out[cols].notna().sum(axis=1)
    return out.sort_values(keys, kind="stable").reset_index(drop=True)


def trend_findings(trend: pd.DataFrame, labels: list[str]) -> list[str]:
    """Plain-language findings about how each relationship moves across all periods."""
    cols, out = [f"rho_{label}" for label in labels], []
    for _, row in trend[trend["moved"]].sort_values("rho_range", ascending=False, kind="stable").iterrows():
        path = " -> ".join("n/a" if pd.isna(row[c]) else f"{row[c]:+.2f}" for c in cols)
        values = row[cols].dropna().to_numpy(dtype=float)
        steady = len(values) >= 3 and (np.all(np.diff(values) > 0) or np.all(np.diff(values) < 0))
        out.append(f"The link between {_name(row['var_x'])} and {_name(row['var_y'])} moved across {', '.join(labels)}: rho {path}"
                   + (" (changing in one direction in every period)." if steady else "."))
    if not trend["moved"].any():
        out.append(f"No relationship between variables moved by {SHIFT_MIN} or more in rho across {', '.join(labels)}.")
    return out


def persistent_trouble(combined: pd.DataFrame, trouble: dict[str, pd.DataFrame], frames: dict[str, pd.DataFrame],
                       labels: list[str]) -> pd.DataFrame:
    """Alerts above the median on both count and MTTR in every period, ranked by burden over all periods."""
    keys = set.intersection(*(set(trouble[label]["alert_key"]) for label in labels))
    out = combined[combined["alert_key"].isin(keys)].sort_values(["burden_mttr_min", "alert_key"], ascending=[False, True],
                                                                  kind="stable").reset_index(drop=True)
    for label in labels:
        out[f"count_{label}"] = out["alert_key"].map(frames[label].set_index("alert_key")["frequency_count"])
        out[f"mttr_{label}"] = out["alert_key"].map(frames[label].set_index("alert_key")["mean_mttr_minutes"])
    out.insert(0, "rank", np.arange(1, len(out) + 1))
    return out.drop(columns=["periods_present"])


def persistent_findings(persistent: pd.DataFrame, labels: list[str]) -> list[str]:
    """One sentence on the alerts that stay frequent and slow in every period."""
    if persistent.empty:
        return [f"No alert is above the median on both count and MTTR in all {len(labels)} periods."]
    top = persistent.iloc[0]
    return [f"{len(persistent)} alerts are above the median on both count and MTTR in every one of the {len(labels)} periods; "
            f"the largest by burden is '{top['alert_description']}' with {top['frequency_count']:,.0f} alerts in total."]


def select_period(inputs: list[Path], config: dict, label: str) -> list[Path]:
    """Find the one workbook for a single period label (for example July_2026)."""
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
    wanted = label.strip().lower().replace(" ", "_")
    hits = [path for path, period in found if period.label.strip().lower().replace(" ", "_") == wanted]
    if len(hits) != 1:
        raise ToolError(f"exactly one workbook for period '{label}'", f"{len(hits)} found; periods available: "
                        f"{sorted(p.label for _, p in found)}", "check --a, or the file names in the input folder")
    return hits


def build_patterns(inputs: list[Path], out: Path, config: dict, first: str, second: str | None = None, *further: str) -> Patterns:
    """Ingest the chosen workbook(s) and analyze each period separately; with two or more periods also compare consecutive
    periods, follow each relationship across all of them and combine them."""
    if second is None and further:
        raise ToolError("a second period before further ones", "periods after a missing one", "pass the labels in order")
    requested = [first] + ([second] if second else []) + list(further)
    files = select_labels(inputs, config, requested) if len(requested) > 1 else select_period(inputs, config, first)
    ctx = Context(files, out, config)
    for stage in (stage_ingest, stage_panel, stage_checks):
        stage(ctx)
    labels = ctx.panel.drop_duplicates("period_label").sort_values("period_start")["period_label"].tolist()
    res = Patterns(ctx, labels)
    min_count, top_n, levels = config["min_count_for_ranking"], config["top_n"], config["pareto_levels"]
    families, method = assign_families(ctx.panel, config, input_folder(ctx.inputs))
    res.notes.append(f"Alert families: {method}.")
    corr, conc, trouble, fams = {}, {}, {}, {}
    for label in labels:
        frame = res.frames[label] = period_frame(ctx.panel, label)
        corr[label] = correlation_table(frame, label, min_count)
        conc[label] = concentration(frame, top_n, levels)
        trouble[label] = double_trouble(frame, min_count)
        fams[label] = family_table(frame, families, label)
        res.findings[label] = period_findings(label, corr[label], conc[label], trouble[label], fams[label], min_count, top_n)
    combined = combine_periods(res.frames)
    quad, cut_count, cut_mttr = upper_right(combined, res.frames, min_count)
    res.tables["combined_alerts"], res.tables["combined_upper_right"] = combined, quad
    res.combined = {"cut_count": cut_count, "cut_mttr": cut_mttr}
    for a, b in zip(labels, labels[1:]):
        finding_key, table_key = pair_keys(a, b, len(labels) > 2)
        shifts = shift_table(corr[a], corr[b])
        persist = persistence(res.frames[a], res.frames[b], min_count)
        res.findings[finding_key] = shift_findings(a, b, shifts, persist, trouble[a], trouble[b])
        res.tables[table_key] = shifts
        res.pairs.append((a, b))
    if len(labels) > 2:
        trend = correlation_trend(corr, labels)
        res.tables["correlation_trend"] = trend
        res.findings["trend"] = trend_findings(trend, labels)
        persistent = persistent_trouble(combined, trouble, res.frames, labels)
        res.tables["persistent_all_periods"] = persistent
        res.findings["persistent"] = persistent_findings(persistent, labels)
    res.tables["correlations"] = pd.concat(corr.values(), ignore_index=True)
    res.tables["concentration"] = pd.DataFrame([{"period": k, **v} for k, v in conc.items()])
    for label in labels:
        res.tables[f"high_count_high_mttr_{label}"[:31]] = trouble[label]
        res.tables[f"bubble_key_{label}"[:31]] = bubble_key(res.frames[label], min_count)
    res.tables["families"] = pd.concat(fams.values(), ignore_index=True)
    res.tables["alert_variables"] = pd.concat(
        [res.frames[k].assign(period=k)[["period", "alert_key", "alert_description", *VARIABLES, "burden_mttr_min"]]
         for k in labels], ignore_index=True)
    res.notes += [
        f"Correlations use alerts that fired at least {min_count} times and need at least {MIN_ALERTS} such alerts; "
        f"a pattern needs |rho| >= {MIN_ABS_RHO} and p < {ALPHA}.",
        "MTTA, MTTR and repair time overlap by definition (MTTR includes MTTA), so their correlations are shown but never reported.",
        "Several pairs are tested per period, so a lone borderline p-value can appear by chance.",
        "A correlation across alerts describes how they line up in this period. It does not show what causes what.",
    ]
    if ctx.panel.drop_duplicates("period_label")["days"].nunique() > 1:
        res.notes.append("The periods differ in length: raw counts differ with length, rank correlations are not affected.")
    return res
