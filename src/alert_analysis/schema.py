"""Sheet names, column names and other layout constants. The only place they are defined."""

import re

FREQUENCY = "frequency"
BREAKDOWN = "breakdown"

SHEET_NAMES = {FREQUENCY: "Alert Frequency & Response", BREAKDOWN: "Alert Breakdown"}

DESCRIPTION = "alert_description"
FREQ_COLUMNS = [DESCRIPTION, "frequency_count", "mean_mtta_minutes", "mean_mttr_minutes"]
BREAK_COLUMNS = [DESCRIPTION, "high", "low", "total_alerts"]
COLUMNS = {FREQUENCY: FREQ_COLUMNS, BREAKDOWN: BREAK_COLUMNS}
COUNT_COLUMNS = ["frequency_count", "high", "low", "total_alerts"]
TIME_COLUMNS = ["mean_mtta_minutes", "mean_mttr_minutes"]

HEADER_SCAN_ROWS = 10
SUMMARY_ROW = re.compile(r"(grand\s*|sub\s*)?totals?(\s+alerts)?\s*:?|sum|overall(\s+total)?", re.IGNORECASE)  # fullmatch
NUMBER_UNIT = re.compile(r"\s*(minutes?|mins?|m)\s*$", re.IGNORECASE)
DURATION_FACTORS = {"minutes": 1.0, "seconds": 1 / 60, "hours": 60.0}

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December"]

PERIODS_CSV = "periods.csv"
ALIASES_CSV = "aliases.csv"
INTERVENTIONS_CSV = "interventions.csv"
FAMILY_OVERRIDES_CSV = "alert_families_override.csv"
SIDE_FILES = {PERIODS_CSV, ALIASES_CSV, INTERVENTIONS_CSV, FAMILY_OVERRIDES_CSV, "SYNTHETIC_DATA.txt"}

PANEL_COLUMNS = [
    "period_label", "period_start", "period_end", "days", "granularity", "in_series",
    "alert_key", "alert_description",
    "frequency_count", "count_per_30d", "mean_mtta_minutes", "mean_mttr_minutes",
    "mean_ttr_total_minutes",
    "high", "low", "total_alerts", "high_share",
    "burden_mtta_min", "burden_mttr_min", "burden_total_min",
]


def normalize_sheet_name(name: str) -> str:
    """Casefold, treat '&' as 'and', collapse whitespace."""
    return " ".join(name.casefold().replace("&", " and ").split())


def normalize_header(text: object) -> str:
    """Casefold and turn spaces, line breaks, hyphens and underscores into single underscores."""
    if text is None:
        return ""
    cleaned = str(text).casefold().strip().rstrip(":").strip()
    return "_".join(re.split(r"[\s_\-]+", cleaned)).strip("_")
