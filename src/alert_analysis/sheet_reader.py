"""Parse one worksheet into a clean table of alert rows (sections 4.1 and 19.2).

Nothing here puts a cell value into a message: only file, sheet, row, cell address and column names.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import pandas as pd
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from alert_analysis.errors import ToolError
from alert_analysis.schema import (
    COLUMNS, DESCRIPTION, DURATION_FACTORS, HEADER_SCAN_ROWS, NUMBER_UNIT, SUMMARY_ROW, TIME_COLUMNS,
    normalize_header,
)


@dataclass
class SheetTable:
    """One parsed sheet: data rows with canonical columns plus structure-only statistics."""

    file: str
    sheet: str
    role: str
    header_row: int
    data: pd.DataFrame
    columns: dict[str, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    column_stats: dict[str, dict[str, int]] = field(default_factory=dict)
    unmatched_headers: list[str] = field(default_factory=list)
    uncached_formulas: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)


def accepted_headers(role: str, aliases: dict[str, list[str]]) -> dict[str, set[str]]:
    """Normalized header texts accepted for each canonical column of a role."""
    return {col: {normalize_header(col), *(normalize_header(a) for a in aliases.get(col, []))} for col in COLUMNS[role]}


def _match_row(cells: tuple, accepted: dict[str, set[str]]) -> dict[str, int]:
    normalized = [normalize_header(c) for c in cells]
    found = {}
    for col, names in accepted.items():
        hits = [i for i, n in enumerate(normalized) if n in names]
        if hits:
            found[col] = hits[0]
    return found


def find_header(rows: list[tuple], accepted: dict[str, set[str]], override: int | None, where: str) -> tuple[int, dict[str, int]]:
    """Return (0-based header row index, canonical column -> 0-based column index)."""
    candidates = [override - 1] if override else range(min(HEADER_SCAN_ROWS, len(rows)))
    matches = {i: _match_row(rows[i], accepted) for i in candidates if i < len(rows)}
    for i, found in matches.items():
        if len(found) == len(accepted):
            return i, found
    best = max(matches, key=lambda i: len(matches[i]), default=0)
    missing = [c for c in accepted if c not in matches.get(best, {})]
    scope = f"row {override}" if override else f"the first {HEADER_SCAN_ROWS} rows"
    raise ToolError(
        f"columns {list(accepted)} in {scope} of {where}",
        f"best candidate row {best + 1} matched {len(accepted) - len(missing)} of {len(accepted)}; missing {missing}",
        f"set column_aliases.<column> in config/config.yaml to the header text used in the file for {missing}, "
        "or header_row.<role> if the header is elsewhere. Run inspect to see matched headers.",
    )


def clean_numeric(raw: pd.Series) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Leniently convert to numbers. Return (values, cleaned_mask, failed_mask)."""
    is_text = raw.map(lambda v: isinstance(v, str))
    is_number = raw.map(lambda v: isinstance(v, (int, float)) and not isinstance(v, bool))
    text = raw.where(is_text, "").astype("string").str.replace("\xa0", " ").str.strip()
    text = text.str.replace(NUMBER_UNIT, "", regex=True).str.replace(r"[,\s]", "", regex=True)
    from_text = pd.to_numeric(text.where(text != ""), errors="coerce")
    values = pd.to_numeric(raw.where(is_number), errors="coerce").fillna(from_text).astype("float64")
    cleaned = is_text & from_text.notna()
    failed = (is_text & (text != "") & from_text.isna()) | (raw.notna() & ~is_text & ~is_number)
    return values, cleaned, failed


def _is_duration(value: object) -> bool:
    return isinstance(value, (time, timedelta, datetime, date))


def _body_frame(rows: list[tuple], header: int, colmap: dict[str, int]) -> pd.DataFrame:
    body = rows[header + 1:]
    frame = pd.DataFrame({col: [r[i] if i < len(r) else None for r in body] for col, i in colmap.items()}, dtype=object)
    frame.insert(0, "row", range(header + 2, header + 2 + len(body)))
    return frame


def _classify(frame: pd.DataFrame, numeric: pd.DataFrame) -> pd.Series:
    """Label each body row: data, blank, summary, or ignored."""
    desc = frame[DESCRIPTION].map(lambda v: "" if v is None else str(v).strip())
    raw = frame.drop(columns="row")
    blank = raw.map(lambda v: v is None or (isinstance(v, str) and not v.strip())).all(axis=1)
    summary = desc.str.fullmatch(SUMMARY_ROW)
    has_number = numeric.notna().any(axis=1)
    kind = pd.Series("ignored", index=frame.index)
    kind[(desc != "") & has_number] = "data"
    kind[(desc != "") & summary] = "summary"
    kind[blank] = "blank"
    return kind


def parse_sheet(ws: Worksheet, ws_formulas: Worksheet, file: str, role: str, config: dict) -> SheetTable:
    """Parse a worksheet into a SheetTable with canonical columns and a source `row` column."""
    where = f"sheet '{ws.title}' of {file}"
    rows = list(ws.iter_rows(min_row=1, min_col=1, values_only=True))
    accepted = accepted_headers(role, config.get("column_aliases") or {})
    header, colmap = find_header(rows, accepted, (config.get("header_row") or {}).get(role), where)
    frame = _body_frame(rows, header, colmap)
    numeric_cols = [c for c in colmap if c != DESCRIPTION]
    _refuse_durations(frame, numeric_cols, colmap, where)
    parsed = {c: clean_numeric(frame[c]) for c in numeric_cols}
    numeric = pd.DataFrame({c: parsed[c][0] for c in numeric_cols})
    kind = _classify(frame, numeric)
    table = SheetTable(file, ws.title, role, header + 1, pd.DataFrame(),
                       {c: get_column_letter(i + 1) for c, i in colmap.items()})
    data = kind == "data"
    _column_stats(table, frame, parsed, data, colmap)
    negative = data & (numeric < 0).any(axis=1)
    for row in frame.loc[negative, "row"]:
        table.dropped.append(f"{where}: row {row} excluded, negative value")
    out = pd.concat([frame.loc[data & ~negative, ["row"]],
                     frame.loc[data & ~negative, DESCRIPTION].map(lambda v: str(v).strip()),
                     numeric.loc[data & ~negative]], axis=1)
    factor = DURATION_FACTORS[config.get("duration_unit", "minutes")]
    for c in (c for c in TIME_COLUMNS if c in out):
        out[c] = out[c] * factor
    table.data = out.reset_index(drop=True)
    table.counts = {"data_rows": int((data & ~negative).sum()), "negative_rows": int(negative.sum()),
                    **{f"{k}_rows": int((kind == k).sum()) for k in ("blank", "summary", "ignored")},
                    **_hidden_counts(ws, frame.loc[data, "row"])}
    table.unmatched_headers = [get_column_letter(i + 1) for i, v in enumerate(rows[header])
                               if v is not None and i not in colmap.values()]
    table.uncached_formulas = _uncached(ws, ws_formulas, header + 2, colmap)
    return table


def _refuse_durations(frame: pd.DataFrame, cols: list[str], colmap: dict[str, int], where: str) -> None:
    for col in cols:
        hits = frame.loc[frame[col].map(_is_duration), "row"]
        if len(hits):
            first = f"{get_column_letter(colmap[col] + 1)}{hits.iloc[0]}"
            raise ToolError(
                f"plain numbers in column {col} of {where}",
                f"{len(hits)} cells stored as Excel date/time/duration values (first at {first})",
                "format those cells as numbers in Excel (for example minutes), then set duration_unit "
                "in config/config.yaml to the unit of those numbers (minutes, seconds or hours)",
            )


def _column_stats(table: SheetTable, frame: pd.DataFrame, parsed: dict, data: pd.Series, colmap: dict[str, int]) -> None:
    for col, (values, cleaned, failed) in parsed.items():
        table.column_stats[col] = {"missing": int((data & values.isna() & ~failed).sum()),
                                   "cleaned": int((data & cleaned).sum()), "failed": int((data & failed).sum())}
        letter = get_column_letter(colmap[col] + 1)
        for row in frame.loc[data & failed, "row"]:
            table.dropped.append(f"sheet '{table.sheet}' of {table.file}: cell {letter}{row} ({col}) not a number, set to missing")


def _hidden_counts(ws: Worksheet, data_rows: pd.Series) -> dict[str, int]:
    hidden_rows = sum(1 for r in data_rows if ws.row_dimensions[r].hidden)
    hidden_cols = sum(d.max - d.min + 1 for d in ws.column_dimensions.values() if d.hidden and d.min)
    return {"hidden_rows": hidden_rows, "hidden_columns": hidden_cols}


def _uncached(ws: Worksheet, ws_formulas: Worksheet, first_row: int, colmap: dict[str, int]) -> list[str]:
    """Cell addresses holding a formula with no cached value."""
    found = []
    for col in colmap.values():
        for row in range(first_row, ws_formulas.max_row + 1):
            if ws_formulas.cell(row, col + 1).data_type == "f" and ws.cell(row, col + 1).value is None:
                found.append(f"{get_column_letter(col + 1)}{row}")
    return found
