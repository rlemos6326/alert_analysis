"""Combine the three monthly workbooks of one quarter into a single quarterly workbook.

Counts are summed and MTTA/MTTR are weighted by count, the same rule used for duplicate rows, so the result is what
one quarterly export would hold. Input workbooks are only read.
"""

import logging
from pathlib import Path

import pandas as pd
from openpyxl import Workbook

from alert_analysis.clean import combine_duplicates, read_aliases
from alert_analysis.errors import ToolError
from alert_analysis.ingest import IngestResult, ingest, input_folder
from alert_analysis.panel import sheet_rows
from alert_analysis.periods import PeriodInfo, quarter_period
from alert_analysis.quality import DataQuality
from alert_analysis.schema import BREAKDOWN, DESCRIPTION, FREQUENCY, SHEET_NAMES

log = logging.getLogger(__name__)

BREAKDOWN_HEADERS = [DESCRIPTION, "HIGH", "LOW", "Total Alerts"]


def find_quarter(periods: list[PeriodInfo], fiscal_start: int) -> PeriodInfo:
    """The quarter that exactly equals three consecutive monthly periods, else a ToolError."""
    months = sorted(periods, key=lambda p: p.start)
    first, last = months[0], months[-1]
    for year in (first.start.year - 1, first.start.year):
        for quarter in range(1, 5):
            candidate = quarter_period(year, quarter, fiscal_start)
            if candidate.start == first.start and candidate.end == last.end:
                return candidate
    raise ToolError("exactly the three months of one quarter", f"periods found: {[p.label for p in months]}",
                    "pass the three consecutive monthly workbooks of one quarter (fiscal_year_start_month in config)")


def check_months(result: IngestResult) -> None:
    """Require three monthly periods with no gap or overlap."""
    periods = result.periods
    if len(periods) != 3 or any(p.granularity != "month" for p in periods):
        raise ToolError("three monthly workbooks", f"{len(periods)} periods found, "
                        f"granularities: {sorted({p.granularity for p in periods})}",
                        "pass --input with exactly the three monthly .xlsx files")
    for before, after in zip(periods, periods[1:]):
        if (after.start - before.end).days != 1:
            raise ToolError("three consecutive months", f"{before.label} and {after.label} are not adjacent",
                            "pass the three monthly files of one quarter")


def _merge(rows: pd.DataFrame, quarter: str, starts: dict[str, object], count_col: str) -> pd.DataFrame:
    """One row per alert for the quarter, with the description from the latest month."""
    ordered = rows.assign(_start=rows["period_label"].map(starts)).sort_values("_start", kind="stable")
    description = ordered.groupby("alert_key")[DESCRIPTION].last()
    data = ordered.drop(columns=[DESCRIPTION, "file", "sheet", "_start"], errors="ignore").assign(period_label=quarter)
    merged = combine_duplicates(data, count_col).drop(columns="period_label")
    merged[DESCRIPTION] = merged["alert_key"].map(description)
    return merged.sort_values("alert_key", kind="stable").reset_index(drop=True)


def combine_months(inputs: list[Path], config: dict) -> tuple[PeriodInfo, dict[str, pd.DataFrame], DataQuality]:
    """Read three monthly workbooks and return the quarter, its two merged tables and the data-quality findings."""
    dq = DataQuality()
    result = ingest(inputs, config, dq)
    check_months(result)
    quarter = find_quarter(result.periods, config["fiscal_year_start_month"])
    aliases = read_aliases(input_folder(inputs))
    starts = {p.label: p.start for p in result.periods}
    tables = {}
    for role, count_col in ((FREQUENCY, "frequency_count"), (BREAKDOWN, "total_alerts")):
        rows = sheet_rows(result, role, aliases, dq)
        if rows.empty:
            raise ToolError(f"the '{SHEET_NAMES[role]}' sheet in every monthly workbook", "no rows found",
                            "run inspect on the files to see which sheets were matched")
        tables[role] = _merge(rows, quarter.label, starts, count_col)
    return quarter, tables, dq


def write_quarter(quarter: PeriodInfo, tables: dict[str, pd.DataFrame], config: dict, out: Path) -> Path:
    """Write the quarterly workbook with both sheets; refuses to overwrite an existing file."""
    path = out / f"{config['file_prefix']}_{quarter.label}.xlsx"
    if path.exists():
        raise ToolError("a new output file name", f"{path.name} already exists in --out",
                        "choose another --out folder or remove the old file yourself")
    freq = tables[FREQUENCY][[DESCRIPTION, "frequency_count", "mean_mtta_minutes", "mean_mttr_minutes"]]
    brk = tables[BREAKDOWN][[DESCRIPTION, "high", "low", "total_alerts"]]
    book = Workbook()
    book.remove(book.active)
    for role, frame, headers in ((FREQUENCY, freq, list(freq.columns)), (BREAKDOWN, brk, BREAKDOWN_HEADERS)):
        sheet = book.create_sheet(SHEET_NAMES[role])
        sheet.append(headers)
        for row in frame.itertuples(index=False):
            sheet.append([None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in row])
    out.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return path
