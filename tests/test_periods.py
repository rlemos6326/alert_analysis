"""Period parsing from file names, overlap and gaps (section 4.2, 4.3). Names only, no files."""

from datetime import date

import pytest

from alert_analysis.periods import choose_series, find_gaps, month_period, parse_name, quarter_period

PREFIX = "operational_incident_report"


@pytest.mark.parametrize("name, label, start, end, granularity", [
    ("operational_incident_report_Q1_2026.xlsx", "Q1_2026", date(2026, 1, 1), date(2026, 3, 31), "quarter"),
    ("operational_incident_report_Q2_2026.xlsx", "Q2_2026", date(2026, 4, 1), date(2026, 6, 30), "quarter"),
    ("operational_incident_report_q3_2025.xlsx", "Q3_2025", date(2025, 7, 1), date(2025, 9, 30), "quarter"),
    ("operational_incident_report_Q4_2025.XLSX", "Q4_2025", date(2025, 10, 1), date(2025, 12, 31), "quarter"),
    ("operational_incident_report_July_2026.xlsx", "July_2026", date(2026, 7, 1), date(2026, 7, 31), "month"),
    ("operational_incident_report_Jul_2026.xlsx", "July_2026", date(2026, 7, 1), date(2026, 7, 31), "month"),
    ("operational_incident_report_September_2026.xlsx", "September_2026", date(2026, 9, 1), date(2026, 9, 30), "month"),
    ("operational_incident_report_Sept_2026.xlsx", "September_2026", date(2026, 9, 1), date(2026, 9, 30), "month"),
    ("operational_incident_report_sep_2026.xlsx", "September_2026", date(2026, 9, 1), date(2026, 9, 30), "month"),
    ("operational_incident_report_February_2028.xlsx", "February_2028", date(2028, 2, 1), date(2028, 2, 29), "month"),
    ("operational-incident-report-Dec-2025.xlsx", "December_2025", date(2025, 12, 1), date(2025, 12, 31), "month"),
    ("operational_incident_report May 2026.xlsx", "May_2026", date(2026, 5, 1), date(2026, 5, 31), "month"),
])
def test_parse_name(name: str, label: str, start: date, end: date, granularity: str) -> None:
    parsed = parse_name(name, PREFIX, 1)
    assert parsed.period.label == label
    assert (parsed.period.start, parsed.period.end, parsed.period.granularity) == (start, end, granularity)
    assert not parsed.copy_marker


def test_copy_marker_and_suffix() -> None:
    parsed = parse_name("operational_incident_report_Q1_2026 (1).xlsx", PREFIX, 1)
    assert parsed.copy_marker and parsed.period.label == "Q1_2026"
    assert parse_name("operational_incident_report_Q1_2026_breakdown.xlsx", PREFIX, 1).suffix == "breakdown"


@pytest.mark.parametrize("name", ["~$operational_incident_report_Q1_2026.xlsx", "notes.xlsx",
                                  "operational_incident_report_Q1_2026.csv"])
def test_ignored_names(name: str) -> None:
    assert parse_name(name, PREFIX, 1) is None


@pytest.mark.parametrize("name", ["operational_incident_report_Q5_2026.xlsx", "operational_incident_report_Julember_2026.xlsx",
                                  "operational_incident_report_2026.xlsx"])
def test_unparseable_period(name: str) -> None:
    assert parse_name(name, PREFIX, 1).period is None


def test_fiscal_quarter() -> None:
    q1 = quarter_period(2026, 1, fiscal_start=7)
    assert (q1.start, q1.end) == (date(2026, 7, 1), date(2026, 9, 30))
    q3 = quarter_period(2026, 3, fiscal_start=7)
    assert (q3.start, q3.end) == (date(2027, 1, 1), date(2027, 3, 31))


def test_partial_month_keeps_quarter_in_series() -> None:
    q1, march = quarter_period(2026, 1, 1), month_period(2026, 3)
    for prefer in ("finest", "coarsest"):
        series, outside = choose_series([q1, march], prefer)
        assert series == [q1] and [p for p, _ in outside] == [march]


def test_full_months_follow_preference() -> None:
    q1 = quarter_period(2026, 1, 1)
    months = [month_period(2026, m) for m in (1, 2, 3)]
    series, outside = choose_series([q1, *months], "finest")
    assert series == months and [p for p, _ in outside] == [q1]
    series, outside = choose_series([q1, *months], "coarsest")
    assert series == [q1] and [p for p, _ in outside] == months


def test_gaps() -> None:
    periods = [quarter_period(2026, 2, 1), month_period(2026, 7), month_period(2026, 9)]
    assert find_gaps(periods) == [(date(2026, 8, 1), date(2026, 8, 31))]
