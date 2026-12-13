"""Find input workbooks, detect periods, locate sheets and pair them per period (sections 4.1 to 4.3)."""

import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from openpyxl import load_workbook

from alert_analysis.errors import ToolError
from alert_analysis.periods import PeriodInfo, choose_series, find_gaps, parse_name, read_periods_csv, unparsed_name_error
from alert_analysis.quality import DataQuality
from alert_analysis.schema import BREAKDOWN, FREQUENCY, SHEET_NAMES, SIDE_FILES, normalize_sheet_name
from alert_analysis.sheet_reader import SheetTable, parse_sheet

log = logging.getLogger(__name__)


@dataclass
class FileRecord:
    """Structure-only facts about one input workbook."""

    path: Path
    period: PeriodInfo
    sheets: list[str] = field(default_factory=list)
    roles: dict[str, str] = field(default_factory=dict)
    tables: dict[str, SheetTable] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


@dataclass
class IngestResult:
    files: list[FileRecord]
    periods: list[PeriodInfo]
    series: list[PeriodInfo]
    tables: dict[str, dict[str, SheetTable]]
    outside_series: list[tuple[PeriodInfo, str]]
    gaps: list[tuple[date, date]]
    ignored_files: dict[str, int]


def input_folder(inputs: list[Path]) -> Path:
    """The folder that holds the inputs and the optional CSV side files."""
    return inputs[0] if inputs[0].is_dir() else inputs[0].parent


def discover(inputs: list[Path], config: dict, dq: DataQuality) -> tuple[list[tuple[Path, PeriodInfo]], dict[str, int]]:
    """List workbooks with their periods; count ignored files."""
    paths = sorted(p for i in inputs for p in (i.iterdir() if i.is_dir() else [i]) if p.is_file())
    fallback = read_periods_csv(input_folder(inputs))
    prefix, fiscal = config["file_prefix"], config["fiscal_year_start_month"]
    found, ignored = [], {"lock_files": 0, "other_files": 0, "side_files": 0}
    for path in paths:
        parsed = parse_name(path.name, prefix, fiscal)
        period = fallback.get(path.name) or (parsed.period if parsed else None)
        if path.name.startswith("~$"):
            ignored["lock_files"] += 1
        elif path.name in SIDE_FILES:
            ignored["side_files"] += 1
        elif period is None and parsed is None:
            ignored["other_files"] += 1
        elif period is None:
            raise unparsed_name_error(path.name, prefix)
        else:
            if parsed and parsed.copy_marker:
                dq.add("file names", f"{path.name}: copy marker in the file name; check it is not a duplicate")
            found.append((path, period))
    log.info("Files: %d workbooks, %d side files (CSV inputs, marker); %d lock files and %d other files ignored",
             len(found), ignored["side_files"], ignored["lock_files"], ignored["other_files"])
    if not found:
        raise ToolError(f"workbooks named {prefix}_<period>_<year>.xlsx in the input",
                        f"0 matching workbooks ({sum(ignored.values())} other files)",
                        "check --input, or set file_prefix in config/config.yaml")
    return sorted(found, key=lambda item: (item[1].start, item[0].name)), ignored


def match_sheets(names: list[str], config: dict) -> dict[str, str]:
    """Map role -> sheet name using config overrides or normalized default names."""
    overrides = config.get("sheet_names") or {}
    roles = {}
    for role, default in SHEET_NAMES.items():
        wanted = normalize_sheet_name(overrides.get(role) or default)
        hits = [n for n in names if normalize_sheet_name(n) == wanted]
        if len(hits) > 1:
            raise ToolError(f"one sheet matching '{default}'", f"{len(hits)} sheets match: {hits}",
                            f"set sheet_names.{role} in config/config.yaml to the exact sheet name")
        if hits:
            roles[role] = hits[0]
    return roles


def read_workbook(path: Path, period: PeriodInfo, config: dict, dq: DataQuality, strict: bool = True) -> FileRecord:
    """Open a workbook read-only (values and formulas) and parse its sheets.

    With strict=False, sheet errors are stored in record.errors instead of raised (for inspect).
    """
    values = load_workbook(path, data_only=True, keep_links=False)
    formulas = load_workbook(path, keep_links=False)
    record = FileRecord(path, period, values.sheetnames, match_sheets(values.sheetnames, config))
    if not record.roles:
        raise ToolError(
            f"a sheet matching '{SHEET_NAMES[FREQUENCY]}' or '{SHEET_NAMES[BREAKDOWN]}' in {path.name}",
            f"sheets found: {len(values.sheetnames)}, none matched",
            "set sheet_names.frequency and sheet_names.breakdown in config/config.yaml, or run inspect to see the sheet list",
        )
    extra = [n for n in values.sheetnames if n not in record.roles.values()]
    if extra:
        dq.add("extra sheets", f"{path.name}: {len(extra)} other sheet(s) ignored: {extra}", level="info")
    for role, sheet in record.roles.items():
        try:
            record.tables[role] = parse_sheet(values[sheet], formulas[sheet], path.name, role, config)
        except ToolError as error:
            if strict:
                raise
            record.errors[role] = str(error)
    return record


def _pair(records: list[FileRecord], dq: DataQuality) -> dict[PeriodInfo, dict[str, SheetTable]]:
    """Group sheet tables by period; refuse two files supplying the same sheet for one period."""
    paired: dict[PeriodInfo, dict[str, SheetTable]] = {}
    for record in records:
        slot = paired.setdefault(record.period, {})
        for role, table in record.tables.items():
            if role in slot:
                raise ToolError(f"one file per period for sheet role '{role}'",
                                f"{slot[role].file} and {table.file} both cover {record.period.label}",
                                "remove one of the two files from the input folder")
            slot[role] = table
    for period, slot in paired.items():
        for role in SHEET_NAMES:
            if role not in slot:
                dq.add("missing sheet", f"{period.label}: no sheet matching '{SHEET_NAMES[role]}'; "
                       f"analyzing what exists. Set sheet_names.{role} in config/config.yaml if it has another name")
    return paired


def ingest(inputs: list[Path], config: dict, dq: DataQuality) -> IngestResult:
    """Read all inputs into sheet tables per period, with overlap and gap decisions recorded in dq."""
    found, ignored = discover(inputs, config, dq)
    records = [read_workbook(path, period, config, dq) for path, period in found]
    return assemble(records, ignored, config, dq)


def assemble(records: list[FileRecord], ignored: dict[str, int], config: dict, dq: DataQuality) -> IngestResult:
    """Pair sheets per period, resolve overlaps and find gaps."""
    paired = _pair(records, dq)
    periods = sorted(paired, key=lambda p: (p.start, p.days))
    series, outside = choose_series(periods, config["prefer_granularity"])
    for period, reason in outside:
        dq.add("overlap", f"{period.label} analyzed per period but kept out of the trend series: {reason}", level="info")
    gaps = find_gaps(series)
    for start, end in gaps:
        dq.add("gaps", f"no data from {start.isoformat()} to {end.isoformat()} (a gap, not zero)")
    if len({p.granularity for p in periods}) > 1:
        dq.add("mixed granularity", "months and quarters in one series: compared on count_per_30d only; "
               "quarters average out spikes that a month would show", level="info")
    return IngestResult(records, periods, series, {p.label: paired[p] for p in periods}, outside, gaps, ignored)
