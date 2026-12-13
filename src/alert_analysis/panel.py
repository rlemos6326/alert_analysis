"""Build the tidy panel: one row per (period, alert_key) (section 4.5)."""

import numpy as np
import pandas as pd

from alert_analysis.clean import alert_key, apply_aliases, combine_duplicates
from alert_analysis.ingest import IngestResult
from alert_analysis.quality import DataQuality
from alert_analysis.schema import BREAKDOWN, DESCRIPTION, FREQUENCY, PANEL_COLUMNS

COUNTS = {FREQUENCY: ["frequency_count"], BREAKDOWN: ["high", "low", "total_alerts"]}


def sheet_rows(result: IngestResult, role: str, aliases: pd.DataFrame, dq: DataQuality) -> pd.DataFrame:
    """All data rows of one sheet role with period_label and alert_key (after aliases), before combining."""
    frames = []
    for label, slot in result.tables.items():
        if role in slot:
            table = slot[role]
            frames.append(table.data.assign(period_label=label, file=table.file, sheet=table.sheet))
    if not frames:
        return pd.DataFrame(columns=["period_label", "alert_key", DESCRIPTION, "row", *COUNTS[role]])
    rows = pd.concat(frames, ignore_index=True)
    rows["alert_key"] = alert_key(rows[DESCRIPTION])
    _warn_duplicates(rows, dq)
    merged = apply_aliases(rows["alert_key"], aliases)
    renamed = merged != rows["alert_key"]
    if renamed.any():
        dq.add("aliases", f"{role} sheet: {int(renamed.sum())} rows renamed by aliases.csv", level="info",
               alerts=merged[renamed].unique().tolist())
    rows["alert_key"] = merged
    return rows


def _warn_duplicates(rows: pd.DataFrame, dq: DataQuality) -> None:
    dup = rows[rows.duplicated(["period_label", "alert_key"], keep=False)]
    for (file, sheet), group in dup.groupby(["file", "sheet"]):
        dq.add("duplicate rows", f"{file}, sheet '{sheet}': rows {group['row'].tolist()} share an alert; combined "
               "(counts summed, MTTA/MTTR weighted by count)", alerts=group["alert_key"].unique().tolist())


def _periods_frame(result: IngestResult) -> pd.DataFrame:
    return pd.DataFrame({
        "period_label": [p.label for p in result.periods],
        "period_start": pd.to_datetime([p.start for p in result.periods]),
        "period_end": pd.to_datetime([p.end for p in result.periods]),
        "days": np.array([p.days for p in result.periods], dtype="int64"),
        "granularity": [p.granularity for p in result.periods],
        "in_series": [p in result.series for p in result.periods],
    })


def _latest_descriptions(rows: list[pd.DataFrame], periods: pd.DataFrame) -> pd.Series:
    both = pd.concat([r[["period_label", "alert_key", DESCRIPTION]] for r in rows], ignore_index=True)
    both = both.merge(periods[["period_label", "period_start"]], on="period_label")
    return both.sort_values(["period_start"], kind="stable").groupby("alert_key")[DESCRIPTION].last()


def build_panel(result: IngestResult, freq_rows: pd.DataFrame, brk_rows: pd.DataFrame) -> pd.DataFrame:
    """Combine both sheets into the panel; absent alerts get count 0 and MTTA/MTTR NaN."""
    periods = _periods_frame(result)
    freq = combine_duplicates(freq_rows.drop(columns=[DESCRIPTION, "file", "sheet"], errors="ignore"), "frequency_count")
    brk = combine_duplicates(brk_rows.drop(columns=[DESCRIPTION, "file", "sheet"], errors="ignore"), "total_alerts")
    keys = pd.DataFrame({"alert_key": sorted(set(freq["alert_key"]) | set(brk["alert_key"]))})
    panel = periods.merge(keys, how="cross")
    panel = panel.merge(freq, on=["period_label", "alert_key"], how="left").merge(brk, on=["period_label", "alert_key"], how="left")
    for role, cols in COUNTS.items():
        present = panel["period_label"].isin([label for label, slot in result.tables.items() if role in slot])
        for c in cols:
            panel[c] = panel[c].astype("float64").mask(present & panel[c].isna(), 0.0)
    panel[DESCRIPTION] = panel["alert_key"].map(_latest_descriptions([freq_rows, brk_rows], periods))
    return derive_columns(panel)[PANEL_COLUMNS].sort_values(["period_start", "days", "alert_key"], kind="stable").reset_index(drop=True)


def derive_columns(panel: pd.DataFrame) -> pd.DataFrame:
    """Add rate, share, end-to-end time and burden columns."""
    p = panel.copy()
    p["count_per_30d"] = p["frequency_count"] * 30 / p["days"]
    p["mean_ttr_total_minutes"] = p["mean_mttr_minutes"]  # MTTR already includes MTTA
    p["high_share"] = p["high"] / p["total_alerts"].replace(0, np.nan)
    absent = p["frequency_count"] == 0
    p["burden_mtta_min"] = (p["frequency_count"] * p["mean_mtta_minutes"]).mask(absent, 0.0)
    p["burden_mttr_min"] = (p["frequency_count"] * p["mean_mttr_minutes"]).mask(absent, 0.0)
    p["burden_total_min"] = p["burden_mttr_min"]
    return p
