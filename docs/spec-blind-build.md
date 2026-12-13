# Alert analysis spec: building without real data

Detailed spec for section 19. `CLAUDE.md` is the entry point. Section numbers are global across `CLAUDE.md` and the files in `docs/`, so "section 5" or "8.2" always means the same thing.

## 19. Building without real data

### 19.1 Situation and rules

The real workbooks are confidential. You will never receive them: no files, screenshots, redacted copies, column dumps or example values. The user will run the finished tool locally on the real files and report back. Therefore:

- Never ask for sample files, screenshots or real values. If something depends on the real layout, make it configurable and add a diagnostic for it.
- Build and test only on synthetic data you generate. Everything fake must look fake (for example `Synthetic alert 014`), in the repo, the tests and the docs.
- Treat the spec as the contract. Where it is ambiguous about layout, choose the tolerant interpretation, support the alternatives behind config options, and state in the report which interpretation was used.
- Expect that the first run on real files may hit a layout detail you could not foresee. The tool must then fail with a message that says exactly what to change in `config/config.yaml`, and that message must be safe to paste back (19.3).

### 19.2 Layout tolerance

Handle each item automatically where possible, and make it overridable in `config/config.yaml` (Appendix A in `docs/spec-analysis.md`). Every item is also a parametrized test variant (19.5).

| Area | Must tolerate | Override |
|---|---|---|
| Sheet names | Different case, extra or trailing spaces, "and" instead of "&", the two sheets in separate workbooks, extra sheets | `sheet_names` |
| Header row | Not on row 1 (title rows or blank rows above), merged header cells, line breaks inside headers, extra columns before, after or between the required ones | `header_row` |
| Header text | Different case, spaces, underscores or hyphens; "Total Alerts" versus `total_alerts`; a trailing colon | `column_aliases` |
| Table body | Blank rows inside the table, notes or footnotes below it, summary rows at the top or bottom. A row is data if it has a non-blank `alert_description`, at least one numeric value, and is not a summary row. Ignore everything else and count it in the log. | none |
| Numbers | Stored as text: thousands separators, surrounding or non-breaking spaces, a trailing unit such as "min". Clean them leniently and report how many values needed cleaning. Real Excel time or duration values are not plain minutes: stop with a clear message and do not guess. | `duration_unit` |
| Formulas | Formula cells with no cached value (file never recalculated): warn with the count and cell addresses, and explain that the file must be opened and saved in Excel once | none |
| Hidden rows and columns | Read them and report how many there were | none |
| File names | `operational_incident_report_<period>_<year>.xlsx` as in 4.2, including `Sept`, upper-case extensions and copy markers | `file_prefix`, optional `periods.csv` in the input folder |

### 19.3 Privacy-safe diagnostics

Errors, warnings, logs and diagnostic files must reference **file name, sheet, row number, cell address and column name**, never alert text or cell values. Aggregate counts are fine. A `--verbose-local` flag may print values to the terminal for the user's own debugging; it must never write them to a file.

`python -m alert_analysis inspect --input <path>` prints, and saves as `<out>/inspect.txt`, a structure-only report:
- each file, the sheets found and which role each one matched
- the detected header row, and the matched and unmatched headers
- counts of data rows, ignored rows, summary rows and hidden rows
- per column: how many values were missing, needed cleaning, or failed to convert
- per period, `sum(frequency_count)` versus `sum(total_alerts)` (numbers only) and whether they match
- the period parsed for each file, its granularity, any overlap decision, and how the sheets were paired

It starts with the line "Contains no alert text. Review before sharing."

`python -m alert_analysis diagnose --input <path>` runs the pipeline stage by stage and writes `<out>/diagnostics.txt`: the `inspect` output, the stage that failed, the exception type, a scrubbed message, the source file and line of the failure (no local variable values), the config in use, and the Python and library versions. The user will review this file and paste it back when something fails.

`python -m alert_analysis selftest` generates synthetic data in a temporary folder with the same generator the tests use, runs the whole pipeline on it and prints where the sample report is. It lets the user confirm the install and see the output format before touching real files.

### 19.4 Messages that tell the user what to do

Every loader error has three parts: what was expected, what was found (structure only), and the exact config key to set. Example: "Sheet matching 'Alert Breakdown' not found in alerts_2026-03.xlsx. Sheets found: 2. Set `sheet_names.breakdown` in config/config.yaml, or run `inspect` to see the sheet list." Never print a bare stack trace without a readable message above it.

### 19.5 Test matrix

- `tests/make_synthetic.py --variant <name>` writes the same planted facts in each layout variant from 19.2. `pytest` parametrizes over all variants and asserts that the loaded panel is identical across them (apart from period metadata).
- Negative tests: each broken-file case produces the three-part message from 19.4, not a bare stack trace.
- Sentinel leak test: put the string `SENTINEL_SECRET_TEXT` in every synthetic alert description and in a few cell values. Run `inspect`, `diagnose`, a deliberately failing load and a normal run. Assert that the sentinel never appears in terminal output, error messages, `run_log.txt`, `inspect.txt` or `diagnostics.txt`. It may appear only in the user-facing results (`summary.md`, `report.html`, `results.xlsx`, `panel.csv`, charts).

### 19.6 README: first run on real files

Write a short README section the user can follow:
1. `python -m alert_analysis selftest`
2. Put the workbooks in a folder outside the project, then `export ALERT_DATA=~/alert_data/in ALERT_OUT=~/alert_data/out`
3. `python -m alert_analysis inspect --input "$ALERT_DATA" --out "$ALERT_OUT"`, then fix whatever it reports through `config/config.yaml`
4. `python -m alert_analysis run --input "$ALERT_DATA" --out "$ALERT_OUT/first_run"`
5. If anything fails: `python -m alert_analysis diagnose --input "$ALERT_DATA" --out "$ALERT_OUT"`, review `diagnostics.txt`, and paste it back.

Explain each config key in the README with one example.
