"""results.xlsx: one sheet per table with bold headers, frozen panes, column widths and number formats."""

from pathlib import Path

import pandas as pd
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

FIRST_SHEETS = ["recommendations", "priority", "what_if", "scoreboard", "scoreboard_changes", "wins", "regressions",
                "alerts", "rank_frequency", "anomalies", "alert_trends"]
MAX_WIDTH = 60
PERCENT_HINTS = ("share", "_pct", "rel_change", "cum_share")


def _number_format(column: str, series: pd.Series) -> str | None:
    if pd.api.types.is_datetime64_any_dtype(series):
        return "yyyy-mm-dd"
    if pd.api.types.is_bool_dtype(series) or not pd.api.types.is_numeric_dtype(series):
        return None
    if any(hint in column for hint in PERCENT_HINTS):
        return "0.0%"
    if pd.api.types.is_integer_dtype(series) or (series.dropna() % 1 == 0).all():
        return "#,##0"
    return "#,##0.00"


def _format_sheet(ws: Worksheet, df: pd.DataFrame) -> None:
    ws.freeze_panes = "A2"
    for i, column in enumerate(df.columns, start=1):
        ws.cell(row=1, column=i).font = Font(bold=True)
        letter = get_column_letter(i)
        values = df[column].astype("string").fillna("")
        longest = int(values.str.len().max()) if len(values) else 0
        ws.column_dimensions[letter].width = min(MAX_WIDTH, max(len(str(column)), longest) + 2)
        fmt = _number_format(column, df[column])
        if fmt:
            for (cell,) in ws.iter_rows(min_row=2, min_col=i, max_col=i, max_row=len(df) + 1):
                cell.number_format = fmt


def sheet_order(names: list[str]) -> list[str]:
    """Key tables first, the rest alphabetically, data quality last."""
    first = [n for n in FIRST_SHEETS if n in names]
    rest = sorted(n for n in names if n not in first and n != "data_quality")
    return first + rest + (["data_quality"] if "data_quality" in names else [])


def write_results(tables: dict[str, pd.DataFrame], path: Path) -> None:
    """Write every table to its own sheet (names cut to Excel's 31-character limit)."""
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for name in sheet_order(list(tables)):
            df = tables[name]
            sheet = name[:31]
            df.to_excel(writer, sheet_name=sheet, index=False)
            _format_sheet(writer.sheets[sheet], df)
