"""Detect the period of each input file from its name, resolve overlaps and find gaps (section 4.2, 4.3)."""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple

import pandas as pd

from alert_analysis.errors import ToolError
from alert_analysis.schema import MONTH_NAMES, MONTHS

NAME_TAIL = re.compile(r"^_(?P<period>[a-z]+\d?)_(?P<year>\d{4})(?:_(?P<suffix>[a-z]+))?$")
COPY_MARKER = re.compile(r"\s*\(\d+\)$")
PERIODS_CSV_COLUMNS = ["file", "period_label", "start_date", "end_date", "granularity"]


@dataclass(frozen=True)
class PeriodInfo:
    """One reporting period."""

    label: str
    start: date
    end: date
    granularity: str

    @property
    def days(self) -> int:
        """Number of days in the period, inclusive."""
        return (self.end - self.start).days + 1

    def overlaps(self, other: "PeriodInfo") -> bool:
        """True if the two periods share at least one day."""
        return self.start <= other.end and other.start <= self.end


class NameParse(NamedTuple):
    period: PeriodInfo | None
    suffix: str
    copy_marker: bool


def _flatten(text: str) -> str:
    return re.sub(r"[\s\-_]+", "_", text.casefold()).strip("_")


def _add_months(year: int, month: int, n: int) -> date:
    index = year * 12 + month - 1 + n
    return date(index // 12, index % 12 + 1, 1)


def month_period(year: int, month: int) -> PeriodInfo:
    """Return the calendar month as a period."""
    start = date(year, month, 1)
    return PeriodInfo(f"{MONTH_NAMES[month - 1]}_{year}", start, _add_months(year, month, 1) - timedelta(days=1), "month")


def quarter_period(year: int, quarter: int, fiscal_start: int) -> PeriodInfo:
    """Return quarter 1-4 of a (fiscal) year, named by the calendar year in which it starts."""
    start = _add_months(year, fiscal_start, 3 * (quarter - 1))
    end = _add_months(start.year, start.month, 3) - timedelta(days=1)
    return PeriodInfo(f"Q{quarter}_{year}", start, end, "quarter")


def parse_name(name: str, prefix: str, fiscal_start: int) -> NameParse | None:
    """Parse '<prefix>_<period>_<year>.xlsx'. None if the prefix or extension does not match."""
    path = Path(name)
    if path.suffix.casefold() != ".xlsx" or name.startswith("~$"):
        return None
    stem = path.stem
    copy_marker = bool(COPY_MARKER.search(stem))
    flat, flat_prefix = _flatten(COPY_MARKER.sub("", stem)), _flatten(prefix)
    if not flat.startswith(flat_prefix):
        return None
    match = NAME_TAIL.match(flat[len(flat_prefix):])
    if not match:
        return NameParse(None, "", copy_marker)
    token, year = match["period"], int(match["year"])
    suffix = match["suffix"] or ""
    if re.fullmatch(r"q[1-4]", token):
        return NameParse(quarter_period(year, int(token[1]), fiscal_start), suffix, copy_marker)
    if token in MONTHS:
        return NameParse(month_period(year, MONTHS[token]), suffix, copy_marker)
    return NameParse(None, suffix, copy_marker)


def read_periods_csv(folder: Path) -> dict[str, PeriodInfo]:
    """Read the optional periods.csv fallback from the input folder, keyed by file name."""
    path = folder / "periods.csv"
    if not path.is_file():
        return {}
    table = pd.read_csv(path, dtype=str)
    missing = [c for c in PERIODS_CSV_COLUMNS if c not in table.columns]
    if missing:
        raise ToolError(f"periods.csv columns {PERIODS_CSV_COLUMNS}", f"missing columns {missing}",
                        "fix the header row of periods.csv in the input folder")
    return {
        row.file: PeriodInfo(row.period_label, date.fromisoformat(row.start_date),
                             date.fromisoformat(row.end_date), row.granularity)
        for row in table.itertuples(index=False)
    }


def unparsed_name_error(name: str, prefix: str) -> ToolError:
    """Error for a file whose period cannot be determined."""
    return ToolError(
        f"a file name like {prefix}_<Q1..Q4 or month>_<year>.xlsx",
        f"{name}: the period or year could not be read from the name",
        "rename the file, or add a row for it to periods.csv in the input folder "
        f"({', '.join(PERIODS_CSV_COLUMNS)})",
    )


def choose_series(periods: list[PeriodInfo], prefer: str) -> tuple[list[PeriodInfo], list[tuple[PeriodInfo, str]]]:
    """Pick a non-overlapping chronological series for trends; every period stays in the analysis.

    When finer periods fully cover a coarser one, `prefer` decides (finest: the months; coarsest: the quarter).
    When they cover it only partly, the coarser period is used so no days are lost.
    Return (series, [(period outside the series, reason)]).
    """
    outside: dict[PeriodInfo, str] = {}
    for coarse in periods:
        inner = [p for p in periods if p != coarse and p.overlaps(coarse)]
        same = [p for p in inner if p.granularity == coarse.granularity]
        if same:
            raise ToolError("periods that do not overlap", f"{coarse.label} overlaps {same[0].label}",
                            "remove one of the two files from the input folder or fix periods.csv")
        inner = [p for p in inner if p.days < coarse.days]
        if not inner:
            continue
        full = sum(p.days for p in inner) == coarse.days and all(coarse.start <= p.start and p.end <= coarse.end for p in inner)
        if full and prefer == "finest":
            outside[coarse] = f"fully covered by {[p.label for p in inner]}; trends use the finer periods"
        else:
            why = "fully covers" if full else "covers more days than"
            for p in inner:
                outside[p] = f"inside {coarse.label}, which {why} it; trends use {coarse.label}"
    series = sorted((p for p in periods if p not in outside), key=lambda p: p.start)
    return series, sorted(outside.items(), key=lambda item: item[0].start)


def find_gaps(periods: list[PeriodInfo]) -> list[tuple[date, date]]:
    """Return (start, end) of every uncovered stretch between consecutive non-overlapping periods."""
    ordered = sorted(periods, key=lambda p: p.start)
    return [(a.end + timedelta(days=1), b.start - timedelta(days=1))
            for a, b in zip(ordered, ordered[1:]) if b.start > a.end + timedelta(days=1)]
