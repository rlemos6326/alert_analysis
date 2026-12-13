"""Top-N rankings, quadrants and response profiles for one period (sections 6.2, 6.3)."""

import numpy as np
import pandas as pd

from alert_analysis.metrics import sort_desc

TIME_RANKINGS = {
    "mtta_mean": "mean_mtta_minutes", "mtta_burden": "burden_mtta_min",
    "mttr_mean": "mean_mttr_minutes", "mttr_burden": "burden_mttr_min",
    "e2e_mean": "mean_ttr_total_minutes", "e2e_burden": "burden_total_min",
}
QUADRANTS = {
    (True, True): ("Frequent and slow", "Top priority"),
    (True, False): ("Frequent and fast", "Noise candidate"),
    (False, True): ("Rare and slow", "Needs preparation"),
    (False, False): ("Rare and fast", "Leave alone"),
}
PROFILES = {
    (True, False): "High MTTA, low MTTR: gap between detection and a human",
    (False, True): "Low MTTA, high MTTR: repair is complex",
    (True, True): "Both high: ownership, severity or resourcing",
    (False, False): "Both low",
}


def _top(df: pd.DataFrame, metric: str, top_n: int) -> pd.DataFrame:
    out = sort_desc(df.dropna(subset=[metric]), metric).head(top_n)
    out.insert(0, "rank", np.arange(1, len(out) + 1))
    return out


def rankings(alerts: pd.DataFrame, top_n: int, min_count: int) -> dict[str, pd.DataFrame]:
    """Frequency ranking (all alerts) and time rankings (alerts with count >= min_count), plus the low-sample appendix."""
    freq = sort_desc(alerts, "frequency_count")
    freq["cum_share"] = freq["share"].cumsum()
    out = {"frequency": _top(freq, "frequency_count", top_n)}
    eligible = alerts[~alerts["low_sample"]]
    for name, metric in TIME_RANKINGS.items():
        out[name] = _top(eligible, metric, top_n)
    out["low_sample"] = sort_desc(alerts[alerts["low_sample"]], "frequency_count")
    return out


def cut_value(values: pd.Series, rule: str) -> float:
    """Median, or a percentile written as 'p75'."""
    return float(values.median() if rule == "median" else values.quantile(int(rule.lstrip("p")) / 100))


def classify(alerts: pd.DataFrame, rule: str) -> tuple[pd.DataFrame, dict[str, float]]:
    """Quadrant (frequency vs MTTR) and response profile (MTTA vs MTTR) for alerts above the min count."""
    df = alerts[~alerts["low_sample"]].dropna(subset=["mean_mtta_minutes", "mean_mttr_minutes"]).copy()
    cuts = {"frequency_count": cut_value(df["frequency_count"], rule),
            "mean_mttr_minutes": cut_value(df["mean_mttr_minutes"], rule),
            "mean_mtta_minutes": cut_value(df["mean_mtta_minutes"], rule)}
    frequent = df["frequency_count"] > cuts["frequency_count"]
    slow = df["mean_mttr_minutes"] > cuts["mean_mttr_minutes"]
    slow_ack = df["mean_mtta_minutes"] > cuts["mean_mtta_minutes"]
    quadrant = pd.Series(list(zip(frequent, slow)), index=df.index)
    df["quadrant"] = quadrant.map(lambda k: QUADRANTS[k][0])
    df["reading"] = quadrant.map(lambda k: QUADRANTS[k][1])
    df["response_profile"] = pd.Series(list(zip(slow_ack, slow)), index=df.index).map(PROFILES)
    return sort_desc(df, "burden_total_min"), cuts
