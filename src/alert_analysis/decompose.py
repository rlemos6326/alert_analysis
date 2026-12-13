"""Why did the totals move? Count decomposition and rate/mix split of weighted times (section 8.3).

Identities: new + disappeared + increases + decreases == delta_total, and rate + mix == M1 - M0.
"""

import numpy as np
import pandas as pd

TIME_METRICS = {"MTTA": "mean_mtta_minutes", "MTTR": "mean_mttr_minutes", "End-to-end (= MTTR)": "mean_ttr_total_minutes"}


def _pair(panel: pd.DataFrame, before: str, after: str, column: str) -> pd.DataFrame:
    cols = list(dict.fromkeys(["alert_key", "frequency_count", "count_per_30d", column]))
    a = panel.loc[panel["period_label"] == before, cols].set_index("alert_key")
    b = panel.loc[panel["period_label"] == after, cols].set_index("alert_key")
    return a.join(b, lsuffix="_0", rsuffix="_1", how="outer").fillna({"count_per_30d_0": 0.0, "count_per_30d_1": 0.0})


def count_decomposition(panel: pd.DataFrame, before: str, after: str) -> pd.DataFrame:
    """Change in alerts per 30 days split into new, disappeared, increases and decreases."""
    df = _pair(panel, before, after, "count_per_30d")
    c0, c1 = df["count_per_30d_0"], df["count_per_30d_1"]
    delta = c1 - c0
    parts = {
        "start": c0.sum(),
        "new alerts": delta[(c0 == 0) & (c1 > 0)].sum(),
        "disappeared alerts": delta[(c0 > 0) & (c1 == 0)].sum(),
        "increases": delta[(c0 > 0) & (c1 > 0) & (delta > 0)].sum(),
        "decreases": delta[(c0 > 0) & (c1 > 0) & (delta < 0)].sum(),
        "end": c1.sum(),
    }
    table = pd.DataFrame({"component": list(parts), "alerts_per_30d": list(parts.values())})
    table["from_period"], table["to_period"] = before, after
    return table


def rate_mix(panel: pd.DataFrame, before: str, after: str, column: str) -> tuple[dict[str, float], pd.DataFrame]:
    """Rate and mix effects for a count-weighted mean time; returns totals and per-alert contributions.

    w = the alert's share of period count among alerts with a known time; m = its mean time.
    New alerts get m0 := m1 and disappeared alerts m1 := m0, so their contribution is all mix.
    """
    df = _pair(panel, before, after, column)
    n0 = df["frequency_count_0"].where(df[f"{column}_0"].notna(), 0.0).fillna(0.0)
    n1 = df["frequency_count_1"].where(df[f"{column}_1"].notna(), 0.0).fillna(0.0)
    w0 = n0 / n0.sum() if n0.sum() else n0
    w1 = n1 / n1.sum() if n1.sum() else n1
    m0 = df[f"{column}_0"].where(n0 > 0, df[f"{column}_1"]).fillna(0.0)
    m1 = df[f"{column}_1"].where(n1 > 0, m0).fillna(0.0)
    contrib = pd.DataFrame({"rate": w0 * (m1 - m0), "mix": (w1 - w0) * m1}, index=df.index)
    contrib["total"] = contrib["rate"] + contrib["mix"]
    m_before, m_after = float((w0 * m0).sum()), float((w1 * m1).sum())
    totals = {"before": m_before, "after": m_after, "change": m_after - m_before,
              "rate": float(contrib["rate"].sum()), "mix": float(contrib["mix"].sum())}
    return totals, contrib.reset_index()


def time_decomposition(panel: pd.DataFrame, before: str, after: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rate/mix split for MTTA, MTTR and end-to-end time, plus the largest per-alert contributions."""
    rows, contribs = [], []
    for name, column in TIME_METRICS.items():
        totals, contrib = rate_mix(panel, before, after, column)
        rows.append({"metric": name, "from_period": before, "to_period": after, **totals})
        contribs.append(contrib.assign(metric=name))
    contributions = pd.concat(contribs, ignore_index=True)
    contributions["abs_total"] = contributions["total"].abs()
    contributions = contributions.sort_values(["metric", "abs_total", "alert_key"], ascending=[True, False, True],
                                              kind="stable").drop(columns="abs_total")
    return pd.DataFrame(rows), contributions.reset_index(drop=True)


def check_identities(counts: pd.DataFrame, times: pd.DataFrame) -> float:
    """Largest absolute violation of the two identities (should be ~0)."""
    parts = counts.set_index("component")["alerts_per_30d"]
    count_gap = abs(parts["end"] - parts["start"] - parts.drop(["start", "end"]).sum())
    time_gap = (times["rate"] + times["mix"] - times["change"]).abs().max()
    return float(np.nanmax([count_gap, time_gap]))
