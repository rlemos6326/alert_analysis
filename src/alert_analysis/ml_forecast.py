"""Indicative next-period forecast (section 9.3), only with at least `min_periods` trend-series periods.

Compares naive (last value), moving average and Theil-Sen trend with rolling-origin validation (time-ordered, never
random). Keeps naive unless another method has a lower mean absolute error. Interval: +/- 1.96 x validation RMSE.
"""

import numpy as np
import pandas as pd
from scipy.stats import theilslopes

from alert_analysis.trends import midpoint_days, series_panel


def _predict(method: str, x: np.ndarray, y: np.ndarray, x_next: float, window: int) -> float:
    if method == "naive":
        return float(y[-1])
    if method == "moving average":
        return float(y[-window:].mean())
    fit = theilslopes(y, x)
    return float(fit.intercept + fit.slope * x_next)


def backtest(x: np.ndarray, y: np.ndarray, min_train: int, window: int) -> pd.DataFrame:
    """Rolling-origin errors per method: train on points before t, predict t."""
    rows = []
    for method in ("naive", "moving average", "Theil-Sen trend"):
        errors = [y[t] - _predict(method, x[:t], y[:t], x[t], window) for t in range(min_train, len(y))]
        rows.append({"method": method, "mae": float(np.mean(np.abs(errors))), "rmse": float(np.sqrt(np.mean(np.square(errors)))),
                     "tests": len(errors)})
    return pd.DataFrame(rows)


def forecast_series(x: np.ndarray, y: np.ndarray, x_next: float, rule: dict) -> dict:
    """Forecast one series with the best method that beats naive (or naive)."""
    scores = backtest(x, y, rule["min_train"], rule["moving_average"])
    naive_mae = scores.loc[scores["method"] == "naive", "mae"].iloc[0]
    better = scores[scores["mae"] < naive_mae - 1e-12].sort_values(["mae", "method"], kind="stable")
    chosen = better.iloc[0] if len(better) else scores[scores["method"] == "naive"].iloc[0]
    value = max(0.0, _predict(chosen["method"], x, y, x_next, rule["moving_average"]))
    half = 1.96 * chosen["rmse"]
    return {"method": chosen["method"], "forecast": value, "low": max(0.0, value - half), "high": value + half,
            "naive_mae": naive_mae, "chosen_mae": chosen["mae"], "last_value": float(y[-1])}


def forecasts(panel: pd.DataFrame, config: dict) -> tuple[pd.DataFrame, str]:
    """Next-period alerts per 30 days for the total and the top alerts of the latest period."""
    rule = config["ml"]["forecast"]
    df = series_panel(panel)
    periods = df.drop_duplicates("period_label")[["period_label", "period_start", "period_end", "days"]]
    columns = ["series", "alert_key", "method", "forecast", "low", "high", "last_value", "naive_mae", "chosen_mae"]
    if len(periods) < rule["min_periods"]:
        return pd.DataFrame(columns=columns), f"Forecast not run: {len(periods)} periods, at least {rule['min_periods']} needed."
    x = midpoint_days(periods["period_start"], periods["period_end"])
    x_next = float(x[-1] + periods["days"].iloc[-1])
    totals = df.groupby("period_label", sort=False)["count_per_30d"].sum().loc[periods["period_label"]].to_numpy()
    rows = [{"series": "All alerts", "alert_key": "", **forecast_series(x, totals, x_next, rule)}]
    latest = df[df["period_label"] == periods["period_label"].iloc[-1]]
    for key in latest.nlargest(rule["top_alerts"], "count_per_30d")["alert_key"]:
        y = df[df["alert_key"] == key].set_index("period_label").loc[periods["period_label"], "count_per_30d"].to_numpy()
        rows.append({"series": key, "alert_key": key, **forecast_series(x, y, x_next, rule)})
    note = (f"Indicative forecast of alerts per 30 days for the period after {periods['period_label'].iloc[-1]} "
            f"(assumed the same length). Methods compared on {len(periods) - rule['min_train']} rolling-origin tests; "
            "naive is kept unless another method has a lower error. Not a prediction to plan on.")
    return pd.DataFrame(rows, columns=columns), note
