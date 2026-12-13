"""Data-quality checks on the ingested tables and the panel (section 5)."""

import difflib
from itertools import combinations

import pandas as pd

from alert_analysis.coverage import DEFAULT_WARN_SHARE, mtta_coverage
from alert_analysis.ingest import IngestResult
from alert_analysis.quality import DataQuality
from alert_analysis.report_blocks import pct
from alert_analysis.schema import BREAKDOWN, FREQUENCY
from alert_analysis.wording import plural

MAX_ADDRESSES = 10


def check_sheets(result: IngestResult, dq: DataQuality) -> None:
    """Rows dropped or coerced, cleaned values, hidden rows and uncached formulas, per sheet."""
    for slot in result.tables.values():
        for table in slot.values():
            where = f"{table.file}, sheet '{table.sheet}'"
            for message in table.dropped:
                dq.add("rows dropped or coerced", message)
            c = table.counts
            dq.add("rows read", f"{where}: header row {table.header_row}; {c['data_rows']} data, {c['summary_rows']} summary, "
                   f"{c['blank_rows']} blank, {c['ignored_rows']} ignored rows", level="info")
            cleaned = sum(s["cleaned"] for s in table.column_stats.values())
            if cleaned:
                dq.add("numbers cleaned", f"{where}: {cleaned} values stored as text were converted to numbers", level="info")
            if c["hidden_rows"] or c["hidden_columns"]:
                dq.add("hidden rows and columns", f"{where}: read {c['hidden_rows']} hidden data rows; "
                       f"{c['hidden_columns']} hidden columns present", level="info")
            if table.uncached_formulas:
                dq.add("uncached formulas", f"{where}: {len(table.uncached_formulas)} formula cells have no saved value "
                       f"(first: {table.uncached_formulas[:MAX_ADDRESSES]}); open and save the file in Excel once")


def check_period_totals(panel: pd.DataFrame, dq: DataQuality) -> pd.DataFrame:
    """Compare sum(frequency_count) with sum(total_alerts) per period; return the table."""
    totals = panel.groupby("period_label", sort=False).agg(
        period_total=("frequency_count", lambda s: s.sum(min_count=1)),
        breakdown_total=("total_alerts", lambda s: s.sum(min_count=1)))
    totals["difference"] = totals["breakdown_total"] - totals["period_total"]
    totals = totals.reset_index()
    for row in totals[totals["difference"].fillna(0) != 0].itertuples():
        differ = panel[(panel["period_label"] == row.period_label) & (panel["frequency_count"] != panel["total_alerts"])]
        dq.add("period totals", f"{row.period_label}: sum(frequency_count) = {row.period_total:g}, "
               f"sum(total_alerts) = {row.breakdown_total:g}, difference {row.difference:+g}; "
               f"alerts that differ: {len(differ)}", alerts=differ["alert_key"].tolist())
    dq.tables["period_totals"] = totals
    return totals


def check_rows(brk_rows: pd.DataFrame, dq: DataQuality) -> None:
    """HIGH + LOW must equal Total Alerts on every breakdown row."""
    bad = brk_rows[(brk_rows["high"] + brk_rows["low"]) != brk_rows["total_alerts"]]
    for (file, sheet), group in bad.groupby(["file", "sheet"]):
        dq.add("high + low != total", f"{file}, sheet '{sheet}': rows {group['row'].tolist()}",
               alerts=group["alert_key"].tolist())


def check_panel(panel: pd.DataFrame, freq_rows: pd.DataFrame, brk_rows: pd.DataFrame, dq: DataQuality,
                warn_share: float = DEFAULT_WARN_SHARE) -> None:
    """Per-alert consistency and suspicious values."""
    both = panel["frequency_count"].notna() & panel["total_alerts"].notna()
    for label, group in panel[both & (panel["frequency_count"] != panel["total_alerts"])].groupby("period_label", sort=False):
        dq.add("frequency_count != total_alerts", f"{label}: {plural(len(group), 'alert')}", alerts=group["alert_key"].tolist())
    _one_sheet_only(freq_rows, brk_rows, dq)
    present = panel[panel["frequency_count"] > 0]
    counts = panel[["frequency_count", "high", "low", "total_alerts"]]
    non_int = (counts.notna() & (counts % 1 != 0)).any(axis=1)
    if non_int.any():
        dq.add("non-integer counts", f"{int(non_int.sum())} alert-periods", alerts=panel.loc[non_int, "alert_key"].unique().tolist())
    for col in ("mean_mtta_minutes", "mean_mttr_minutes"):
        zero = present[present[col] == 0]
        if len(zero):
            dq.add("zero times", f"{col} is 0 for {len(zero)} alert-periods", alerts=zero["alert_key"].unique().tolist())
        p99 = present[col].quantile(0.99)
        extreme = present[present[col] > p99]
        if len(extreme):
            dq.add("extreme times", f"{col} above the 99th percentile for {len(extreme)} alert-periods",
                   level="info", alerts=extreme["alert_key"].unique().tolist())
    for label, group in present[present["mean_mtta_minutes"] > present["mean_mttr_minutes"]].groupby("period_label", sort=False):
        dq.add("MTTA above MTTR", f"{label}: {plural(len(group), 'alert')} have MTTA > MTTR, but MTTR includes MTTA; "
               "check the source; repair time is unknown for these", alerts=group["alert_key"].tolist())
    for row in mtta_coverage(panel).itertuples():
        if row.share_alerts_missing > warn_share:
            dq.add("MTTA coverage", f"{row.period}: MTTA is missing on {pct(row.share_alerts_missing, 1)} of alerts "
                   f"({row.rows_missing_mtta} of {row.alert_rows} rows); weighted MTTA describes only the rest and may not "
                   "compare with periods that have fuller coverage")
    low = present[present["frequency_count"] <= 2]
    if len(low):
        dq.add("low sample", f"{len(low)} alert-periods with a count of 1 or 2", level="info", alerts=low["alert_key"].unique().tolist())


def _one_sheet_only(freq_rows: pd.DataFrame, brk_rows: pd.DataFrame, dq: DataQuality) -> None:
    for label in sorted(set(freq_rows["period_label"]) & set(brk_rows["period_label"])):
        f = set(freq_rows.loc[freq_rows["period_label"] == label, "alert_key"])
        b = set(brk_rows.loc[brk_rows["period_label"] == label, "alert_key"])
        for only, sheet, other in ((f - b, FREQUENCY, BREAKDOWN), (b - f, BREAKDOWN, FREQUENCY)):
            if only:
                dq.add("alert in one sheet only", f"{label}: {len(only)} alerts in the {sheet} sheet but not the {other} sheet",
                       alerts=list(only))


def alias_suggestions(panel: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """Likely-duplicate alert pairs: similar keys that never appear in the same period. Never merged automatically."""
    seen = panel[panel["frequency_count"].fillna(0) + panel["total_alerts"].fillna(0) > 0]
    periods = seen.groupby("alert_key")["period_label"].agg(set)
    rows = []
    for a, b in combinations(sorted(periods.index), 2):
        if periods[a] & periods[b]:
            continue
        score = difflib.SequenceMatcher(None, a, b).ratio()
        if score >= threshold:
            rows.append({"alert_key_a": a, "alert_key_b": b, "similarity": round(score, 3)})
    return pd.DataFrame(rows, columns=["alert_key_a", "alert_key_b", "similarity"])
