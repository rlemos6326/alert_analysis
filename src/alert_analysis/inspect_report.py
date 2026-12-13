"""Structure-only report of the input files (section 19.3). Never includes alert text or cell values."""

import pandas as pd

from alert_analysis.clean import read_aliases
from alert_analysis.errors import ToolError
from alert_analysis.ingest import FileRecord, assemble, discover, input_folder, read_workbook
from alert_analysis.panel import build_panel, sheet_rows
from alert_analysis.quality import DataQuality
from alert_analysis.schema import BREAKDOWN, FREQUENCY
from alert_analysis.validate import check_period_totals

HEADER = "Contains no alert text. Review before sharing."


def _sheet_lines(record: FileRecord) -> list[str]:
    lines = [f"  sheets found ({len(record.sheets)}): {record.sheets}"]
    for role in (FREQUENCY, BREAKDOWN):
        if role not in record.roles:
            lines.append(f"  {role}: no matching sheet")
            continue
        lines.append(f"  {role}: sheet '{record.roles[role]}'")
        if role in record.errors:
            lines += ["    ERROR " + line for line in record.errors[role].splitlines()]
            continue
        t = record.tables[role]
        lines.append(f"    header row {t.header_row}; matched columns {t.columns}; unmatched header columns {t.unmatched_headers}")
        lines.append("    rows: " + ", ".join(f"{k.removesuffix('_rows')} {v}" for k, v in t.counts.items() if k.endswith("_rows")))
        lines.append(f"    hidden columns: {t.counts['hidden_columns']}; uncached formula cells: {len(t.uncached_formulas)}")
        for col, s in t.column_stats.items():
            lines.append(f"    {col}: missing {s['missing']}, cleaned {s['cleaned']}, failed {s['failed']}")
    return lines


def _read_all(inputs: list, config: dict, dq: DataQuality, lines: list[str]) -> tuple[list[FileRecord], dict, bool]:
    found, ignored = discover(inputs, config, dq)
    lines.append(f"Workbooks: {len(found)}; side files: {ignored['side_files']}; "
                 f"ignored: {ignored['lock_files']} lock files, {ignored['other_files']} other files")
    records, failed = [], False
    for path, period in found:
        lines.append("")
        lines.append(f"{path.name}: period {period.label} ({period.granularity}, {period.start} to {period.end}, {period.days} days)")
        try:
            record = read_workbook(path, period, config, dq, strict=False)
        except ToolError as error:
            lines += ["  ERROR " + line for line in str(error).splitlines()]
            failed = True
            continue
        lines += _sheet_lines(record)
        records.append(record)
    return records, ignored, failed or any(r.errors for r in records)


def _period_lines(records: list[FileRecord], ignored: dict, inputs: list, config: dict, dq: DataQuality) -> list[str]:
    result = assemble(records, ignored, config, dq)
    lines = ["", "Pairing:"]
    for label, slot in result.tables.items():
        lines.append(f"  {label}: " + "; ".join(f"{role} from {t.file}" for role, t in slot.items()))
    lines += [f"  outside trend series {p.label}: {reason}" for p, reason in result.outside_series]
    lines += [f"  gap: {start} to {end}" for start, end in result.gaps]
    aliases = read_aliases(input_folder(inputs))
    panel = build_panel(result, sheet_rows(result, FREQUENCY, aliases, dq), sheet_rows(result, BREAKDOWN, aliases, dq))
    totals = check_period_totals(panel, dq)
    lines += ["", "Period totals (sum of frequency_count vs sum of total_alerts):"]
    for row in totals.itertuples():
        match = "match" if row.difference == 0 else "DIFFER" if pd.notna(row.difference) else "n/a"
        lines.append(f"  {row.period_label}: {row.period_total:g} vs {row.breakdown_total:g} ({match})")
    return lines


def inspect_report(inputs: list, config: dict) -> str:
    """Build the inspect text: files, sheets, headers, row counts, column stats, periods and totals."""
    dq = DataQuality()
    lines = [HEADER, "", f"file_prefix: {config['file_prefix']}"]
    records, ignored, failed = _read_all(inputs, config, dq, lines)
    if failed:
        lines += ["", "Pairing and period totals skipped: fix the errors above first."]
    else:
        lines += _period_lines(records, ignored, inputs, config, dq)
    return "\n".join(lines) + "\n"
