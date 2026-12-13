"""Transparent priority score (section 9.4): weighted sum of rank-normalized components, each shown.

Components (0 to 1, higher = more urgent): burden (end-to-end alert-minutes in the latest period), HIGH volume,
persistence (share of trend-series periods the alert fired in) and trend (count slope as % of mean per 30 days,
only for alerts whose count trend is labelled rising). Each is a percentile rank where ties share the top rank
and a zero value scores 0.
"""

import pandas as pd

from alert_analysis.trends import series_panel

COMPONENTS = ["burden", "high_volume", "persistence", "trend"]


def rank_component(values: pd.Series) -> pd.Series:
    """Percentile rank (ties take the highest rank); zero or missing scores 0."""
    return values.rank(pct=True, method="max").where(values > 0, 0.0).fillna(0.0)


def priority_scores(panel: pd.DataFrame, alerts: pd.DataFrame, trends: pd.DataFrame | None, weights: dict) -> pd.DataFrame:
    """One row per alert of the latest period with each component, the weighted score and its rank."""
    series = series_panel(panel)
    presence = series.groupby("alert_key")["frequency_count"].agg(lambda s: float((s > 0).mean()))
    latest_high = series[series["period_label"] == series["period_label"].iloc[-1]].set_index("alert_key")["high"]
    df = alerts[["alert_key", "alert_description", "burden_total_min"]].copy()
    df["high"] = df["alert_key"].map(latest_high).fillna(0.0)
    df["presence_share"] = df["alert_key"].map(presence)
    if trends is not None and len(trends):
        counts = trends[trends["metric"] == "count_per_30d"]
        slope = counts.set_index("alert_key")["pct_of_mean_per_30d"].where(counts.set_index("alert_key")["direction"] == "rising")
        df["trend_pct_per_30d"] = df["alert_key"].map(slope)
    else:
        df["trend_pct_per_30d"] = float("nan")
    df["burden"] = rank_component(df["burden_total_min"])
    df["high_volume"] = rank_component(df["high"])
    df["persistence"] = rank_component(df["presence_share"])
    df["trend"] = rank_component(df["trend_pct_per_30d"])
    df["priority_score"] = sum(weights[c] * df[c] for c in COMPONENTS)
    df = df.sort_values(["priority_score", "alert_key"], ascending=[False, True], kind="stable").reset_index(drop=True)
    df.insert(0, "priority_rank", range(1, len(df) + 1))
    return df
