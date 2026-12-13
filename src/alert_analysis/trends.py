"""Trends over the trend series: Theil-Sen slope and Kendall tau, chronic offenders (section 8.4).

x is the period midpoint in days (periods have unequal lengths and gaps); slopes are per 30 days.
Fewer than min_periods_for_direction points: insufficient data. Fewer than min_periods_for_trend_test: direction only.
Like movement (8.2), a direction also needs the fitted change over the span to reach an absolute minimum, so a
single extra event in a rare alert (or a month next to a quarter) is not called a trend.
"""

import numpy as np
import pandas as pd
from scipy.stats import kendalltau, theilslopes

ALERT_METRICS = {"count_per_30d": "alerts per 30 days", "mean_mtta_minutes": "MTTA (min)",
                 "mean_mttr_minutes": "MTTR (min)", "mean_ttr_total_minutes": "end-to-end (min)"}
PORTFOLIO_METRICS = {"alerts_per_30d": "alerts per 30 days", "high_per_30d": "HIGH per 30 days",
                     "weighted_mtta_minutes": "weighted MTTA (min)", "weighted_mttr_minutes": "weighted MTTR (min)",
                     "weighted_e2e_minutes": "weighted end-to-end (min)"}


def midpoint_days(start: pd.Series, end: pd.Series) -> np.ndarray:
    """Period midpoints as day numbers."""
    mid = start + (end - start) / 2
    return (mid - pd.Timestamp("1970-01-01")).dt.total_seconds().to_numpy() / 86400


def min_abs_change(metric: str, config: dict) -> float:
    """Absolute guard for a metric: alerts per 30 days for counts, minutes for times."""
    return config["min_abs_change_per_30d"] if "per_30d" in metric else config["min_abs_change_minutes"]


def trend_stats(x: np.ndarray, y: np.ndarray, config: dict, min_abs: float) -> dict:
    """Slope, % of mean per 30 days, Kendall tau and a guarded label for one series."""
    known = ~np.isnan(y)
    x, y = x[known], y[known]
    n = len(y)
    out = {"n_periods": n, "slope_per_30d": np.nan, "pct_of_mean_per_30d": np.nan, "fitted_change": np.nan, "kendall_tau": np.nan,
           "p_value": np.nan, "direction": "insufficient data", "trend": "insufficient data"}
    if n < config["min_periods_for_direction"]:
        return out
    slope = theilslopes(y, x).slope * 30
    mean = y.mean()
    pct = slope / mean * 100 if mean > 0 else 0.0
    fitted_change = slope * (x.max() - x.min()) / 30
    threshold = config["trend_flat_pct_per_30d"]
    direction = "rising" if pct >= threshold else "falling" if pct <= -threshold else "flat"
    if abs(fitted_change) < min_abs:
        direction = "flat"
    out.update(slope_per_30d=slope, pct_of_mean_per_30d=pct, fitted_change=fitted_change, direction=direction)
    if n < config["min_periods_for_trend_test"]:
        out["trend"] = f"{direction} (direction only, {n} periods)"
        return out
    tau, p = kendalltau(x, y) if np.ptp(y) > 0 else (np.nan, np.nan)
    significant = bool(p < config["trend_alpha"]) if not np.isnan(p) else False
    trend = direction if significant and direction != "flat" else "no clear trend"
    if significant and direction == "flat" and abs(fitted_change) >= min_abs:
        trend = f"slight {'rise' if slope > 0 else 'fall'} (consistent, under {threshold}% per 30 days)"
    out.update(kendall_tau=tau, p_value=p, trend=trend)
    return out


def series_panel(panel: pd.DataFrame) -> pd.DataFrame:
    """Panel rows of the trend series only, chronological, with midpoint day numbers."""
    df = panel[panel["in_series"]].sort_values(["period_start", "alert_key"], kind="stable").copy()
    df["x_days"] = midpoint_days(df["period_start"], df["period_end"])
    return df


def alert_trends(panel: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Trend statistics per alert and metric."""
    df = series_panel(panel)
    rows = []
    for key, group in df.groupby("alert_key", sort=True):
        for metric, name in ALERT_METRICS.items():
            stats = trend_stats(group["x_days"].to_numpy(), group[metric].to_numpy(dtype="float64"), config,
                                min_abs_change(metric, config))
            rows.append({"alert_key": key, "alert_description": group["alert_description"].iloc[-1],
                         "metric": metric, "metric_name": name, **stats})
    return pd.DataFrame(rows)


def portfolio_trends(wide: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Trend statistics for portfolio KPIs from the scoreboard."""
    x = midpoint_days(wide["period_start"], wide["period_end"])
    rows = [{"metric": m, "metric_name": name,
             **trend_stats(x, wide[m].to_numpy(dtype="float64"), config, min_abs_change(m, config))}
            for m, name in PORTFOLIO_METRICS.items()]
    return pd.DataFrame(rows)


def chronic_offenders(panel: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Alerts present in at least `presence` of periods and in the top N in at least `top_share` of them."""
    df = series_panel(panel)
    df = df.sort_values(["period_label", "count_per_30d", "alert_key"], ascending=[True, False, True], kind="stable")
    df["rank"] = df.groupby("period_label").cumcount() + 1
    df["in_top"] = (df["rank"] <= config["top_n"]) & (df["frequency_count"] > 0)
    stats = df.groupby("alert_key").agg(alert_description=("alert_description", "last"),
                                        periods=("period_label", "nunique"),
                                        present=("frequency_count", lambda s: int((s > 0).sum())),
                                        in_top=("in_top", "sum"),
                                        mean_per_30d=("count_per_30d", "mean"))
    stats["presence_share"] = stats["present"] / stats["periods"]
    stats["top_share"] = stats["in_top"] / stats["periods"]
    rule = config["chronic"]
    chronic = stats[(stats["presence_share"] >= rule["presence"]) & (stats["top_share"] >= rule["top_share"])]
    return chronic.sort_values(["top_share", "mean_per_30d"], ascending=False, kind="stable").reset_index()


def seasonality_note(panel: pd.DataFrame) -> str:
    """Seasonality is only assessed with at least two full years of the trend series."""
    df = series_panel(panel)
    years = (df["period_end"].max() - df["period_start"].min()).days / 365.25
    if years < 2:
        return f"Seasonality not assessed: the data covers {years:.1f} years; at least two full cycles are needed."
    return "Seasonality not modelled; compare the same period year over year in the scoreboard."
