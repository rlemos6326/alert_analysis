"""Sheet 1 metrics: weighted times, KPIs, burden, Pareto, rankings, quadrants (section 6).

Every portfolio time is count-weighted. Distributions of per-alert means are labeled as such.
"""

import numpy as np
import pandas as pd

ALERT_COLUMNS = [
    "alert_key", "alert_description", "frequency_count", "count_per_30d", "share",
    "mean_mtta_minutes", "mean_mttr_minutes", "mean_ttr_total_minutes", "ack_share",
    "burden_mtta_min", "burden_mttr_min", "burden_total_min", "low_sample",
]


def weighted_mean(values: pd.Series, weights: pd.Series) -> float:
    """sum(w * v) / sum(w) over rows where v is known; NaN when no weight."""
    known = values.notna() & weights.notna()
    total = weights[known].sum()
    return float((values[known] * weights[known]).sum() / total) if total > 0 else np.nan


def latest_label(panel: pd.DataFrame) -> str:
    """The most recent period of the trend series."""
    series = panel[panel["in_series"]]
    return str(series.loc[series["period_end"].idxmax(), "period_label"])


def alert_table(panel: pd.DataFrame, label: str, min_count: int) -> pd.DataFrame:
    """Per-alert metrics for one period, alerts that fired only, sorted by count."""
    df = panel[(panel["period_label"] == label) & (panel["frequency_count"] > 0)].copy()
    df["share"] = df["frequency_count"] / df["frequency_count"].sum()
    df["ack_share"] = df["mean_mtta_minutes"] / df["mean_ttr_total_minutes"].replace(0, np.nan)
    df["low_sample"] = df["frequency_count"] < min_count
    return sort_desc(df[ALERT_COLUMNS], "frequency_count")


def sort_desc(df: pd.DataFrame, metric: str) -> pd.DataFrame:
    """Metric descending, alert_key ascending as tie-breaker; NaN last."""
    return df.sort_values([metric, "alert_key"], ascending=[False, True], na_position="last", kind="stable").reset_index(drop=True)


def gini(counts: pd.Series) -> float:
    """Gini coefficient of alert counts (0 = even, 1 = one alert has everything)."""
    x = np.sort(counts.to_numpy(dtype="float64"))
    n = len(x)
    if n == 0 or x.sum() == 0:
        return np.nan
    return float(2 * np.sum(np.arange(1, n + 1) * x) / (n * x.sum()) - (n + 1) / n)


def period_kpis(alerts: pd.DataFrame, top_n: int, targets: dict) -> dict:
    """Portfolio KPIs for one period from its alert table."""
    count = alerts["frequency_count"]
    both = alerts["mean_mtta_minutes"].notna() & alerts["mean_mttr_minutes"].notna()
    w_mtta_both = weighted_mean(alerts.loc[both, "mean_mtta_minutes"], count[both])
    w_mttr_both = weighted_mean(alerts.loc[both, "mean_mttr_minutes"], count[both])
    share = count / count.sum() if count.sum() else count
    kpis = {
        "total_alerts": float(count.sum()),
        "distinct_alerts": int(len(alerts)),
        "weighted_mtta_minutes": weighted_mean(alerts["mean_mtta_minutes"], count),
        "weighted_mttr_minutes": weighted_mean(alerts["mean_mttr_minutes"], count),
        "weighted_e2e_minutes": weighted_mean(alerts["mean_mttr_minutes"], count),
        "ack_share": w_mtta_both / w_mttr_both if w_mttr_both > 0 else np.nan,
        "top_n_share": float(count.nlargest(top_n).sum() / count.sum()) if count.sum() else np.nan,
        "hhi": float((share ** 2).sum()),
        "gini": gini(count),
        "long_tail_alerts": int((count <= 2).sum()),
        "burden_total_min": float(alerts["burden_total_min"].sum()),
        "unweighted_mean_of_alert_mtta": float(alerts["mean_mtta_minutes"].mean()),
        "unweighted_mean_of_alert_mttr": float(alerts["mean_mttr_minutes"].mean()),
    }
    for col, name in (("mean_mtta_minutes", "mtta"), ("mean_mttr_minutes", "mttr"), ("mean_ttr_total_minutes", "e2e")):
        for q in (50, 90, 95):
            kpis[f"alert_means_{name}_p{q}"] = float(alerts[col].quantile(q / 100))
    for name, col in (("mtta", "mean_mtta_minutes"), ("mttr", "mean_mttr_minutes")):
        target = (targets or {}).get(f"{name}_minutes")
        if target is not None:
            kpis[f"alerts_over_{name}_target"] = int((alerts[col] > target).sum())
    return kpis


def kpis_by_period(panel: pd.DataFrame, config: dict) -> pd.DataFrame:
    """One KPI row per period, chronological, with period metadata and alerts per 30 days."""
    meta = panel.drop_duplicates("period_label")[["period_label", "period_start", "period_end", "days", "granularity", "in_series"]]
    rows = []
    for row in meta.itertuples(index=False):
        alerts = alert_table(panel, row.period_label, config["min_count_for_ranking"])
        rows.append({**row._asdict(), **period_kpis(alerts, config["top_n"], config.get("targets"))})
    table = pd.DataFrame(rows)
    table.insert(table.columns.get_loc("total_alerts") + 1, "alerts_per_30d", table["total_alerts"] * 30 / table["days"])
    return table


def pareto(alerts: pd.DataFrame, metric: str) -> pd.DataFrame:
    """Alerts sorted by metric with share and cumulative share."""
    out = sort_desc(alerts[["alert_key", "alert_description", metric]], metric)
    out["share"] = out[metric] / out[metric].sum()
    out["cum_share"] = out["share"].cumsum()
    out.insert(0, "rank", np.arange(1, len(out) + 1))
    return out


def alerts_to_reach(pareto_table: pd.DataFrame, level: float) -> int:
    """How many top alerts it takes to reach a cumulative share."""
    reached = pareto_table["cum_share"] >= level - 1e-12
    return int(reached.to_numpy().argmax()) + 1 if reached.any() else len(pareto_table)


def pareto_summary(alerts: pd.DataFrame, levels: list[float]) -> pd.DataFrame:
    """Alerts needed for each Pareto level, for volume and for end-to-end burden."""
    rows = []
    for metric, name in (("frequency_count", "alerts (volume)"), ("burden_total_min", "end-to-end burden")):
        table = pareto(alerts, metric)
        rows += [{"measure": name, "level": level, "alerts_needed": alerts_to_reach(table, level),
                  "alerts_total": len(table)} for level in levels]
    return pd.DataFrame(rows)
