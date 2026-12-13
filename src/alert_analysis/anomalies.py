"""Univariate anomalies against prior periods only (section 8.5).

robust z = 0.6745 * (x - median(history)) / MAD(history). A flag needs |z| >= threshold and the movement guards
(absolute and relative change). If MAD is 0, the guards alone decide. New and disappeared alerts are events, not
anomalies. Flags are ranked by burden and capped at top_k_flags.
"""

import numpy as np
import pandas as pd

from alert_analysis.trends import ALERT_METRICS, PORTFOLIO_METRICS, min_abs_change, series_panel


def robust_scores(values: np.ndarray, min_history: int) -> pd.DataFrame:
    """For each position with enough prior non-missing points: value, history median, MAD, robust z."""
    rows = []
    for t, x in enumerate(values):
        history = values[:t][~np.isnan(values[:t])]
        if np.isnan(x) or len(history) < min_history:
            continue
        median = float(np.median(history))
        mad = float(np.median(np.abs(history - median)))
        z = 0.6745 * (x - median) / mad if mad > 0 else np.nan
        rows.append({"position": t, "value": float(x), "history_median": median, "mad": mad, "robust_z": z,
                     "history_all_zero": bool((history == 0).all())})
    return pd.DataFrame(rows, columns=["position", "value", "history_median", "mad", "robust_z", "history_all_zero"])


def flag(scores: pd.DataFrame, is_count: bool, min_abs: float, config: dict) -> pd.DataFrame:
    """Apply the z threshold, the movement guards and the event exclusion."""
    s = scores.copy()
    s["change"] = s["value"] - s["history_median"]
    s["rel_change"] = s["change"] / s["history_median"].abs().replace(0, np.nan)
    guard = (s["change"].abs() >= min_abs) & (s["rel_change"].abs().fillna(np.inf) >= config["min_rel_change"])
    event = (s["value"] == 0) | s["history_all_zero"] if is_count else pd.Series(False, index=s.index)
    by_z = s["robust_z"].abs() >= config["robust_z_threshold"]
    s["method"] = np.where(s["mad"] > 0, "robust z", "MAD is 0: change guards only")
    s["flagged"] = ~event & guard & np.where(s["mad"] > 0, by_z, True)
    return s


def alert_anomalies(panel: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, dict[str, int]]:
    """Flagged alert-period-metric points ranked by burden, plus counts of what was evaluated."""
    df = series_panel(panel)
    labels = df.drop_duplicates("period_label")["period_label"].tolist()
    found, evaluated = [], 0
    for key, group in df.groupby("alert_key", sort=True):
        burden = group["burden_total_min"].to_numpy()
        for metric in ALERT_METRICS:
            scores = robust_scores(group[metric].to_numpy(dtype="float64"), config["min_history_periods"])
            evaluated += len(scores)
            flagged = flag(scores, metric == "count_per_30d", min_abs_change(metric, config), config)
            flagged = flagged[flagged["flagged"]]
            if len(flagged):
                flagged = flagged.assign(alert_key=key, alert_description=group["alert_description"].iloc[-1],
                                         metric=metric, period_label=[labels[p] for p in flagged["position"]],
                                         burden_total_min=burden[flagged["position"]])
                found.append(flagged)
    columns = ["alert_key", "alert_description", "metric", "period_label", "value", "history_median", "mad", "robust_z",
               "change", "rel_change", "method", "burden_total_min"]
    table = pd.concat(found, ignore_index=True)[columns] if found else pd.DataFrame(columns=columns)
    table = table.sort_values(["burden_total_min", "alert_key", "metric"], ascending=[False, True, True], kind="stable")
    summary = {"evaluated_points": evaluated, "flagged": len(table), "insufficient_history_periods": min(
        config["min_history_periods"], len(labels))}
    return table.head(config["top_k_flags"]).reset_index(drop=True), summary


def portfolio_anomalies(wide: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Flagged points in portfolio KPIs."""
    found = []
    for metric, name in PORTFOLIO_METRICS.items():
        scores = robust_scores(wide[metric].to_numpy(dtype="float64"), config["min_history_periods"])
        flagged = flag(scores, False, min_abs_change(metric, config), config)
        flagged = flagged[flagged["flagged"]]
        if len(flagged):
            found.append(flagged.assign(metric=metric, metric_name=name,
                                        period_label=wide["period_label"].to_numpy()[flagged["position"]]))
    columns = ["metric", "metric_name", "period_label", "value", "history_median", "robust_z", "change", "rel_change", "method"]
    return pd.concat(found, ignore_index=True)[columns] if found else pd.DataFrame(columns=columns)


def events(movement: pd.DataFrame) -> pd.DataFrame:
    """New and disappeared alerts from the latest movement table: events, not anomalies."""
    cols = ["alert_key", "status", "from_period", "to_period", "count_per_30d_0", "count_per_30d_1"]
    return movement.loc[movement["status"].isin(["New", "Resolved"]), cols].reset_index(drop=True)
