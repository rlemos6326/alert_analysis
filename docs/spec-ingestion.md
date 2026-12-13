# Alert analysis spec: ingestion and data quality

Detailed spec for sections 4 and 5. `CLAUDE.md` is the entry point. Section numbers are global across `CLAUDE.md` and the files in `docs/`, so "section 5" or "8.2" always means the same thing.

## 4. Ingestion

### 4.1 Loading and validation
- Accept a directory or a list of `.xlsx` files (`--input`). Each workbook holds both sheets. Ignore Excel lock files (`~$*.xlsx`) and any other file that does not match the naming pattern in 4.2, and count them in the log.
- The real files cannot be inspected during development (section 19). Every layout assumption below (sheet names, column names, header row, duration unit) must be overridable in `config/config.yaml`, and the loader must follow the tolerance rules in 19.2.
- Match sheet names after normalizing: casefold, collapse whitespace, treat "&" and "and" as the same.
- Find the header row by scanning the first 10 rows for the required columns. Do not assume row 1.
- Normalize columns to snake_case: `alert_description, frequency_count, mean_mtta_minutes, mean_mttr_minutes` and `alert_description, high, low, total_alerts`. Tolerate case and whitespace differences. If columns are missing, fail with a message listing expected versus found.
- Drop fully blank rows. Detect summary rows ("Total", "Grand total" and similar) and keep them out of the alert rows. Log every row dropped; never drop silently. The period total is computed as `sum(frequency_count)` of the alert rows; do not search the sheets for any other total.
- Coerce numerics with `pd.to_numeric(errors="coerce")` and log every value that became NaN. Negative values are errors: exclude the row and log it.
- Duplicate `alert_description` inside one file: combine them (sum counts; count-weighted means for MTTA/MTTR; sum high/low/total) and warn.

### 4.2 Period detection
- Files are named `operational_incident_report_<period>_<year>.xlsx` (the prefix is `file_prefix` in config). `<period>` is `Q1` to `Q4` or a month name, full or abbreviated, case-insensitive (`July`, `Jul`, `September`, `Sept`, `Sep`). `<year>` has four digits. Known examples: `Q1_2026`, `Q2_2026`, `July_2026`, `September_2026`. Tolerate `-` or spaces instead of `_`, an upper-case `.XLSX`, and a trailing copy marker such as ` (1)` (warn about it).
- Quarters are calendar quarters (Q1 = Jan to Mar) unless `fiscal_year_start_month` says otherwise. A month file covers that calendar month; a quarter file covers its three months.
- Fallback for a name that does not parse: an optional `periods.csv` in the input folder (`file, period_label, start_date, end_date, granularity`). Never infer a period from the file's modified time. If a period cannot be determined, stop and tell the user which file to rename.
- Two files with the same period: stop and name both files.
- Each period gets: `period_label, period_start, period_end, days, granularity (month|quarter)`. Order periods by `period_start`.
- The files arrive with gaps (for example Q1, Q2, July and September, with August missing). Report each gap in the data-quality section. A gap is a gap, not a zero: never fill a missing period with counts or times.
- If a workbook has only one of the two sheets, analyze what exists and warn.

### 4.3 Mixed granularity and overlap
- Counts scale with period length. Whenever comparing across periods, use `count_per_30d = frequency_count * 30 / days` (this also corrects for 28 to 31 day months). Raw counts still appear in tables.
- MTTA/MTTR are means and need no rate normalization. When rolling months up to quarters, use count-weighted means.
- If monthly files and a quarterly file cover the same dates, never use both. Default: keep the finest granularity, and report which file was excluded and why (`prefer_granularity` in config can override).
- Periods have unequal lengths and gaps. For slopes and trend tests use the period midpoint (as a day number) on the x axis, not the period index, and express slopes per 30 days.
- A quarter averages out spikes that a month would show. Say so in the caveats whenever months and quarters appear in one series, and compare them only on `count_per_30d`.
- Never join monthly and quarterly points on one line without normalization. Plot `count_per_30d` on a date axis, use different markers for month and quarter, and break the line across a gap.

### 4.4 Alert identity
- `alert_key` = description stripped, casefolded, whitespace collapsed. Nothing more by default.
- Real data will have variants (instance IDs, hostnames, reworded text). Support an optional `aliases.csv` (`raw_pattern, canonical_name`) in the input folder for human-approved merges. It holds alert text, so it lives with the data, never in the project.
- Optionally write likely-duplicate candidates (difflib or TF-IDF cosine above a threshold) to `alias_suggestions.csv`. **Never merge automatically.**
- Keep `alert_description` as the original text from the most recent period for display.

### 4.5 The tidy panel (central data structure)
One row per `(period, alert_key)`, long format, in a DataFrame called `panel`:

```text
period_label, period_start, period_end, days, granularity,
alert_key, alert_description,
frequency_count, count_per_30d, mean_mtta_minutes, mean_mttr_minutes,
mean_ttr_total_minutes,
high, low, total_alerts, high_share,
burden_mtta_min, burden_mttr_min, burden_total_min
```

- An alert absent from a period gets count 0 (and high/low/total 0) but **MTTA/MTTR = NaN**, because they are undefined, not zero. Never fill MTTA/MTTR with 0.
- `high_share = high / total_alerts` (NaN when total is 0).
- `mean_ttr_total_minutes = mean_mtta_minutes + mean_mttr_minutes` (NaN if either is NaN), and `burden_total_min = burden_mtta_min + burden_mttr_min`.
- All analysis modules take `panel` as input. Save it as `panel.csv` in the output folder.

## 5. Data quality report

Fail loudly on schema errors. Warn on soft issues, and collect all warnings into a "Data quality" section of the report:
- **Period totals**: show `sum(frequency_count)` (the period total) and `sum(total_alerts)` from the breakdown sheet for every period. If they differ, warn with both numbers and the difference, and list the alerts that differ. There is no external control total.
- Rows dropped or coerced, with reasons.
- `high + low != total_alerts` per row.
- `frequency_count != total_alerts` per alert and period (list the alerts).
- Alerts present in one sheet but missing from the other.
- Non-integer counts, MTTA/MTTR of 0 or extreme outliers (for example above the 99th percentile), counts of 1 or 2 (low sample).
- Alerts that look like duplicates (alias suggestions).
- Gaps in the period sequence (for example a missing month).
- Mixed granularity or overlap decisions made.
