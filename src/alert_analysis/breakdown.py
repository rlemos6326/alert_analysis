"""Sheet 2 analysis: HIGH and LOW totals, top alerts, severity mix, joined views (section 7).

Severity findings are hypotheses (for example possibly inconsistent severity assignment), never causes.
"""

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from alert_analysis.metrics import pareto, sort_desc

MIN_ALERTS_FOR_CORRELATION = 5
BREAKDOWN_COLUMNS = [
    "alert_key", "alert_description", "high", "low", "total_alerts", "high_share", "severity_mix",
    "minority_share", "mixed_flag", "frequency_count", "mean_mtta_minutes", "mean_mttr_minutes", "burden_total_min",
    "low_sample",
]


def totals_by_period(panel: pd.DataFrame) -> pd.DataFrame:
    """HIGH, LOW, Total and HIGH share per period, chronological; NaN where the breakdown sheet is missing."""
    grouped = panel.groupby("period_label", sort=False).agg(
        period_start=("period_start", "first"), days=("days", "first"), in_series=("in_series", "first"),
        high=("high", lambda s: s.sum(min_count=1)), low=("low", lambda s: s.sum(min_count=1)),
        total_alerts=("total_alerts", lambda s: s.sum(min_count=1)))
    grouped["high_share"] = grouped["high"] / grouped["total_alerts"].replace(0, np.nan)
    grouped["high_per_30d"] = grouped["high"] * 30 / grouped["days"]
    grouped["low_per_30d"] = grouped["low"] * 30 / grouped["days"]
    return grouped.reset_index()


def severity_table(panel: pd.DataFrame, label: str, min_count: int, min_share: float) -> pd.DataFrame:
    """Per-alert HIGH/LOW for one period with severity mix and the mixed-severity flag, sorted by total."""
    df = panel[(panel["period_label"] == label) & (panel["total_alerts"] > 0)].copy()
    df["severity_mix"] = np.select([df["low"] == 0, df["high"] == 0], ["high_only", "low_only"], "mixed")
    df["minority_share"] = np.minimum(df["high"], df["low"]) / df["total_alerts"]
    df["low_sample"] = df["total_alerts"] < min_count
    df["mixed_flag"] = (df["severity_mix"] == "mixed") & (df["minority_share"] >= min_share) & ~df["low_sample"]
    return sort_desc(df[BREAKDOWN_COLUMNS], "total_alerts")


def top_severity(severity: pd.DataFrame, column: str, top_n: int) -> pd.DataFrame:
    """Top N alerts by HIGH or LOW count with share and cumulative share of that severity."""
    table = pareto(severity[severity[column] > 0], column)
    return table.merge(severity[["alert_key", "total_alerts", "high_share", "mean_mtta_minutes", "mean_mttr_minutes"]],
                       on="alert_key").head(top_n)


def frequent_high(severity: pd.DataFrame, top_n: int) -> pd.DataFrame:
    """Top HIGH alerts, marking those fixed faster than the median MTTR (noise candidates that page people)."""
    eligible = severity[~severity["low_sample"]]
    cut = eligible["mean_mttr_minutes"].median()
    top = top_severity(severity, "high", top_n)
    top["fast_fix"] = top["mean_mttr_minutes"] <= cut
    top["mttr_median_cut"] = cut
    return top


def high_share_vs_mtta(severity: pd.DataFrame) -> dict[str, float]:
    """Spearman rank correlation between HIGH share and MTTA over alerts above the min count."""
    df = severity[~severity["low_sample"]].dropna(subset=["high_share", "mean_mtta_minutes"])
    if len(df) < MIN_ALERTS_FOR_CORRELATION or df["high_share"].nunique() < 2:
        return {"n": len(df), "rho": np.nan, "p_value": np.nan}
    result = spearmanr(df["high_share"], df["mean_mtta_minutes"])
    return {"n": len(df), "rho": float(result.statistic), "p_value": float(result.pvalue)}


def mix_summary(severity: pd.DataFrame) -> pd.DataFrame:
    """Count of alerts and alert volume per severity mix."""
    out = severity.groupby("severity_mix").agg(alerts=("alert_key", "size"), total_alerts=("total_alerts", "sum"))
    out = out.reindex(["high_only", "mixed", "low_only"]).fillna(0)
    out["flagged_mixed"] = [0, int(severity["mixed_flag"].sum()), 0]
    return out.reset_index()
