"""How much of each period's alert volume has an MTTA, and what that means for comparing periods.

Rows without an MTTA are left out of the weighted MTTA (never counted as 0), so a period with low coverage reports an
average over only part of its alerts. All numbers come from the panel; the wording only describes patterns.
"""

import numpy as np
import pandas as pd

from alert_analysis.metrics import weighted_mean
from alert_analysis.report_blocks import Block, minutes, num, pct

DEFAULT_WARN_SHARE = 0.25  # warn when MTTA is missing on more than this share of a period's alerts
SPREAD_NOTE = 0.25         # coverage differing by more than this between periods makes MTTA comparisons weak


def mtta_coverage(panel: pd.DataFrame, labels: list[str] | None = None) -> pd.DataFrame:
    """One row per period: alert rows, rows and share of alerts without MTTA, and weighted MTTR with and without it."""
    present = panel[panel["frequency_count"] > 0]
    order = labels or present.drop_duplicates("period_label").sort_values("period_start")["period_label"].tolist()
    rows = []
    for label in order:
        group = present[present["period_label"] == label]
        count, mtta, mttr = group["frequency_count"], group["mean_mtta_minutes"], group["mean_mttr_minutes"]
        missing = mtta.isna()
        total = count.sum()
        rows.append({
            "period": label, "alert_rows": len(group), "rows_missing_mtta": int(missing.sum()),
            "share_alerts_missing": count[missing].sum() / total if total > 0 else np.nan,
            "share_alerts_with_mtta": count[~missing].sum() / total if total > 0 else np.nan,
            "mttr_with_mtta": weighted_mean(mttr[~missing], count[~missing]),
            "mttr_without_mtta": weighted_mean(mttr[missing], count[missing]),
        })
    return pd.DataFrame(rows)


def coverage_display(cov: pd.DataFrame) -> pd.DataFrame:
    """The coverage table as text for the dashboards."""
    return pd.DataFrame({
        "Period": cov["period"],
        "Rows missing MTTA": [f"{num(m)} of {num(n)}" for m, n in zip(cov["rows_missing_mtta"], cov["alert_rows"])],
        "Share of alerts missing MTTA": cov["share_alerts_missing"].map(lambda v: pct(v, 1)),
        "Alerts with MTTA": cov["share_alerts_with_mtta"].map(lambda v: pct(v, 1)),
        "Weighted MTTR, with MTTA": cov["mttr_with_mtta"].map(minutes),
        "Weighted MTTR, without MTTA": cov["mttr_without_mtta"].map(minutes),
    })


def coverage_notes(cov: pd.DataFrame, warn_share: float = DEFAULT_WARN_SHARE) -> list[str]:
    """Plain-language reading of the coverage table; numbers are filled in from it."""
    notes = ["Weighted MTTA is an average over alerts that have an MTTA. Rows without one are left out, not counted as 0, "
             "so it describes only that share of the period's alerts."]
    valid = cov.dropna(subset=["share_alerts_with_mtta"])
    if valid.empty:
        return notes
    low = valid[valid["share_alerts_missing"] > warn_share]
    for row in low.itertuples():
        notes.append(f"{row.period}: MTTA covers only {pct(row.share_alerts_with_mtta, 1)} of alerts, so its weighted MTTA is partial.")
    spread = valid["share_alerts_with_mtta"].max() - valid["share_alerts_with_mtta"].min()
    if len(valid) > 1 and spread > SPREAD_NOTE:
        best = valid.loc[valid["share_alerts_with_mtta"].idxmax(), "period"]
        worst = valid.loc[valid["share_alerts_with_mtta"].idxmin(), "period"]
        notes.append(f"Coverage differs by {spread * 100:.0f} percentage points between {worst} and {best}. Compare MTTA across periods with "
                     "care, and prefer MTTR, which has a value for every alert.")
    for row in valid.itertuples():
        if pd.notna(row.mttr_without_mtta) and row.share_alerts_missing > warn_share and row.mttr_without_mtta != row.mttr_with_mtta:
            direction = "higher" if row.mttr_without_mtta > row.mttr_with_mtta else "lower"
            notes.append(f"{row.period}: alerts without MTTA have a {direction} weighted MTTR ({minutes(row.mttr_without_mtta)}) than "
                         f"those with it ({minutes(row.mttr_with_mtta)}), so the missing rows are not a random sample. "
                         "A pattern in the numbers, not a cause; ask the data owner how MTTA is recorded.")
    return notes


def coverage_blocks(cov: pd.DataFrame, warn_share: float = DEFAULT_WARN_SHARE) -> list[Block]:
    """Dashboard blocks: heading, table and explanation."""
    return [Block("h2", "MTTA coverage"), Block("table", coverage_display(cov)),
            Block("bullets", coverage_notes(cov, warn_share))]
