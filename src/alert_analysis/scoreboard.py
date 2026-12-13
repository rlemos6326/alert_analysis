"""KPI scoreboard over the trend series with changes vs previous, year-ago and baseline periods (section 8.1).

For every KPI lower is better. Counts are compared per 30 days so months and quarters are comparable.
"""

import numpy as np
import pandas as pd

from alert_analysis.breakdown import totals_by_period
from alert_analysis.metrics import kpis_by_period

KPIS = {
    "alerts_per_30d": "Alerts per 30 days",
    "high_per_30d": "HIGH per 30 days",
    "low_per_30d": "LOW per 30 days",
    "high_share": "HIGH share",
    "distinct_alerts": "Distinct alerts",
    "weighted_mtta_minutes": "Weighted MTTA (min)",
    "weighted_mttr_minutes": "Weighted MTTR (min)",
    "weighted_e2e_minutes": "Weighted end-to-end, = MTTR incl. MTTA (min)",
    "ack_share": "Acknowledgement share",
    "top_n_share": "Top-N share",
}
REFERENCES = ("previous", "year_ago", "baseline")


def scoreboard_wide(panel: pd.DataFrame, config: dict) -> pd.DataFrame:
    """One row per trend-series period with every KPI plus the raw total."""
    kpis = kpis_by_period(panel, config)
    severity = totals_by_period(panel)[["period_label", "high", "low", "high_share", "high_per_30d", "low_per_30d"]]
    wide = kpis.merge(severity, on="period_label", how="left")
    return wide[wide["in_series"]].sort_values("period_start", kind="stable").reset_index(drop=True)


def _reference_rows(wide: pd.DataFrame) -> dict[str, list[int | None]]:
    """For each period, the row index of its previous, same-period-last-year and baseline periods."""
    starts, grains = list(wide["period_start"]), list(wide["granularity"])
    year_ago = []
    for start, grain in zip(starts, grains):
        target = start - pd.DateOffset(years=1)
        hits = [i for i, (s0, g0) in enumerate(zip(starts, grains)) if s0 == target and g0 == grain]
        year_ago.append(hits[0] if hits else None)
    return {"previous": [None] + list(range(len(starts) - 1)), "year_ago": year_ago,
            "baseline": [None] + [0] * (len(starts) - 1)}


def label_change(change: pd.Series, relative: pd.Series, tolerance: float) -> pd.Series:
    """improving / worsening / flat for lower-is-better values; n/a without a reference."""
    out = np.select([change.isna(), relative.abs() < tolerance, change < 0], ["n/a", "flat", "improving"], "worsening")
    return pd.Series(out, index=change.index)


def scoreboard_long(wide: pd.DataFrame, tolerance: float) -> pd.DataFrame:
    """One row per (period, KPI): value and change vs each reference period with a label."""
    refs = _reference_rows(wide)
    frames = []
    for kpi, name in KPIS.items():
        frame = wide[["period_label", "granularity"]].assign(kpi=kpi, kpi_name=name, value=wide[kpi].to_numpy())
        for ref in REFERENCES:
            positions = refs[ref]
            ref_values = pd.Series([wide[kpi].iloc[p] if p is not None else np.nan for p in positions], index=wide.index)
            ref_labels = [wide["period_label"].iloc[p] if p is not None else "" for p in positions]
            change = frame["value"] - ref_values
            relative = change / ref_values.abs().replace(0, np.nan)
            frame[f"{ref}_period"] = ref_labels
            frame[f"{ref}_value"] = ref_values
            frame[f"{ref}_change"] = change
            frame[f"{ref}_pct"] = relative
            for_label = relative.mask(relative.isna() & (change == 0), 0.0).fillna(np.inf)
            frame[f"{ref}_status"] = label_change(change, for_label, tolerance)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)
