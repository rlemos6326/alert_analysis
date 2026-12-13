"""Per-alert movement between two trend-series periods: status, wins and regressions (section 8.2).

Counts are compared per 30 days. A change counts only if it passes both the absolute and the relative guard.
"""

import numpy as np
import pandas as pd

from alert_analysis.metrics import sort_desc

METRICS = {"mtta": "mean_mtta_minutes", "mttr": "mean_mttr_minutes", "e2e": "mean_ttr_total_minutes"}
KEEP = ["alert_key", "frequency_count", "count_per_30d", "high", "low", "days", *METRICS.values()]


def series_labels(panel: pd.DataFrame) -> list[str]:
    """Trend-series period labels in chronological order."""
    series = panel[panel["in_series"]].drop_duplicates("period_label").sort_values("period_start", kind="stable")
    return series["period_label"].tolist()


def _side(panel: pd.DataFrame, label: str, suffix: str) -> pd.DataFrame:
    df = panel.loc[panel["period_label"] == label, KEEP].copy()
    df["high_per_30d"] = df["high"] * 30 / df["days"]
    df["low_per_30d"] = df["low"] * 30 / df["days"]
    df["burden_per_30d"] = (df["count_per_30d"] * df["mean_ttr_total_minutes"]).mask(df["frequency_count"] == 0, 0.0)
    return df.drop(columns=["high", "low", "days"]).set_index("alert_key").add_suffix(suffix)


def _guarded(change: pd.Series, base: pd.Series, min_abs: float, min_rel: float) -> tuple[pd.Series, pd.Series]:
    """(improved, worsened) masks requiring both |change| >= min_abs and |change| / base >= min_rel."""
    relative = change / base.replace(0, np.nan)
    big = (change.abs() >= min_abs) & (relative.abs() >= min_rel)
    return big & (change < 0), big & (change > 0)


def compare_periods(panel: pd.DataFrame, before: str, after: str, config: dict) -> pd.DataFrame:
    """One row per alert seen in either period with changes and statuses."""
    df = _side(panel, before, "_0").join(_side(panel, after, "_1"), how="inner")
    df = df[(df["frequency_count_0"] > 0) | (df["frequency_count_1"] > 0)].copy()
    df["rate_change"] = df["count_per_30d_1"] - df["count_per_30d_0"]
    df["rate_pct"] = df["rate_change"] / df["count_per_30d_0"].replace(0, np.nan)
    for name in [*METRICS, "high_per_30d", "low_per_30d"]:
        col = METRICS.get(name, name)
        df[f"{name}_change"] = df[f"{col}_1"] - df[f"{col}_0"]
    df["impact_burden_per_30d"] = df["burden_per_30d_1"] - df["burden_per_30d_0"]
    min_count = config["min_count_for_ranking"]
    c0, c1 = df["frequency_count_0"], df["frequency_count_1"]
    better, worse = _guarded(df["rate_change"], df["count_per_30d_0"], config["min_abs_change_per_30d"], config["min_rel_change"])
    df["status"] = np.select(
        [(c0 == 0) & (c1 > 0), (c0 > 0) & (c1 == 0), (c0 < min_count) & (c1 < min_count), better, worse],
        ["New", "Resolved", "Insufficient data", "Improving", "Worsening"], "Stable")
    t_better, t_worse = _guarded(df["e2e_change"], df["mean_ttr_total_minutes_0"], config["min_abs_change_minutes"],
                                 config["min_rel_change"])
    enough = (c0 >= min_count) & (c1 >= min_count) & df["e2e_change"].notna()
    df["time_status"] = np.select([~enough, t_better, t_worse], ["Insufficient data", "Improving", "Worsening"], "Stable")
    df.insert(0, "from_period", before)
    df.insert(1, "to_period", after)
    return df.reset_index()


def wins_and_regressions(movement: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Wins (fewer alerts or faster) and regressions (more alerts, new, or slower), largest burden change first."""
    win = movement["status"].isin(["Improving", "Resolved"]) | (movement["time_status"] == "Improving")
    loss = movement["status"].isin(["Worsening", "New"]) | (movement["time_status"] == "Worsening")
    wins = movement[win].assign(order=-movement.loc[win, "impact_burden_per_30d"])
    regressions = movement[loss].assign(order=movement.loc[loss, "impact_burden_per_30d"])
    return (sort_desc(wins, "order").drop(columns="order"), sort_desc(regressions, "order").drop(columns="order"))
