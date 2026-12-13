# Alert analysis

Offline tool that reads the periodic alert workbooks (`operational_incident_report_<period>_<year>.xlsx`) and writes
charts, tables and a written report that answer two questions: what should we fix first, and is what we did working?

## Setup

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
uv run --no-sync pytest -q
```

`--no-sync` stops uv from contacting the package index at run time. After setup nothing is downloaded.

## First run on real files

Run these in your own terminal, not inside a Claude Code session.

1. `uv run --no-sync python -m alert_analysis selftest` checks the install on synthetic data and prints where the sample report is.
2. Put the workbooks in a folder outside this project, then `export ALERT_DATA=~/alert_data/in ALERT_OUT=~/alert_data/out`.
3. `uv run --no-sync python -m alert_analysis inspect --input "$ALERT_DATA" --out "$ALERT_OUT"` prints a structure-only report (also saved as `inspect.txt`). Fix anything it reports through `config/config.yaml`.
4. `uv run --no-sync python -m alert_analysis run --input "$ALERT_DATA" --out "$ALERT_OUT/first_run"` writes the analysis. Add `--only frequency` or `--only breakdown` to analyse one sheet.
5. If anything fails: `uv run --no-sync python -m alert_analysis diagnose --input "$ALERT_DATA" --out "$ALERT_OUT"`, read `diagnostics.txt`, and paste it back.

`--verbose-local` (before the command) prints error details to your terminal only, never to a file.

## Compare two periods (management dashboard)

```bash
uv run --no-sync python -m alert_analysis compare --input "$ALERT_DATA" --a Q1_2026 --b Q2_2026 --out "$ALERT_OUT/Q1-vs-Q2"
```

`--a` (earlier) and `--b` (later) are period labels taken from the file names, e.g. `Q1_2026`, `July_2026`. The input
folder may hold other workbooks; only the two named ones are read. Overlapping periods are refused. It writes
`dashboard.html` (self-contained), `dashboard.pdf`, `dashboard.xlsx` and `charts/*.png`: headline KPIs (alerts per
30 days, HIGH and LOW, weighted MTTA, MTTR and end-to-end time), the biggest regressions and wins, new and
disappeared alerts, the rate/mix split of the time changes, and a fix-first list. Counts are compared per 30 days.

### Three or more periods side by side

Add `--c` with the further period labels: `compare --a Q1_2026 --b Q2_2026 --c Q3_2026 --out ...`. Same three files
(`dashboard.html`, `.pdf`, `.xlsx`), but with every KPI as one column per period, the ten biggest alerts of the last
period across all periods, wins and regressions for each consecutive step, alerts that rose or fell in every period,
and alerts that first appeared or stopped firing. Periods may not overlap.

## Patterns and correlations per period

```bash
uv run --no-sync python -m alert_analysis patterns --input "$ALERT_DATA" --a Q1_2026 --b Q2_2026 --out "$ALERT_OUT/patterns"
# three or more periods: add --c Q3_2026 (consecutive comparisons plus a trend across all)
```

Each period is analyzed separately, then compared. Omit `--b` to analyze one period alone (for example `--a July_2026`);
then there is no comparison, shift chart or combining. It writes `dashboard.html` (one self-contained page with every chart and table), `patterns.md`, `patterns.xlsx` and `charts/*.png`:
Spearman correlations across alerts (count, MTTA, MTTR, repair time, HIGH share), Pareto concentration, alerts that are
both frequent and slow, alert families, and how the relationships shift between the periods. Pairs tied by definition
(MTTR includes MTTA) are shown but never reported. Findings describe patterns, not causes.

## Combine three months into a quarter

```bash
python -m alert_analysis combine --input "$ALERT_DATA/operational_incident_report_July_2026.xlsx" \
  "$ALERT_DATA/operational_incident_report_August_2026.xlsx" "$ALERT_DATA/operational_incident_report_September_2026.xlsx" \
  --out ~/alert_data/q3
```

Writes `operational_incident_report_Q3_2026.xlsx` (both sheets, same layout) to `--out`. Counts, HIGH, LOW and Total are
summed; MTTA and MTTR are weighted by count. It needs exactly the three consecutive months of one quarter and never
overwrites a file or touches the inputs. If the new file sits in the same folder as the monthly files, the loader treats
the months and the quarter as overlapping and keeps only one in the trend series, so put it in a folder with the other
quarterly files instead.

## Local platform (automatic runs and a browser dashboard)

```bash
cd frontend && npm install && npm run build && cd ..     # once, and after front-end changes
python -m alert_analysis serve --input ~/alert_data/in --store ~/alert_data/store
```

Open `http://127.0.0.1:8765`. While `serve` is running it watches the input folder and runs inspect, run, compare and patterns whenever a workbook appears or changes. The page lists runs, lets you queue compare or patterns for chosen periods, searches alerts across periods with trend charts, and previews each dashboard. It listens on this machine only; nothing leaves it. The store folder must be outside the project and the input folder, and it holds the alert text used for search, so treat it as confidential.

**Sharing with teammates.** Create logins with `python -m alert_analysis adduser --store ~/alert_data/store --user NAME`, then start with `serve ... --share --host 0.0.0.0 --allow <your subnet>`. Teammates open `http://<your-machine>:8765` and sign in; all logged-in users have full access. Use `--tls-cert` and `--tls-key` for HTTPS, otherwise passwords travel unencrypted, so use only a network you trust. Details: `docs/spec-platform.md` section 21.6.

## Outputs (in `--out`)

`summary.md`, `report.html` (one self-contained file), `results.xlsx` (one sheet per table), `panel.csv`, `charts/*.png` (charts 1-9 for the latest period; the same charts for every period, including the latest, in
`charts/by_period/<period>/`),
`alert_families.csv`, `alias_suggestions.csv`, `run_log.txt` (structure only) and `config_used.yaml`.

## Optional files in the input folder

These hold alert text, so they live with the data, never in this project.

| File | Columns | Purpose |
|---|---|---|
| `aliases.csv` | `raw_pattern, canonical_name` | Merge renamed alerts you approve; `*` wildcards allowed. Candidates appear in `alias_suggestions.csv`. |
| `interventions.csv` | `date, alert_description` (or `ALL`)`, action, owner` | Before/after comparison and chart markers. Dates as `2026-01-15`. |
| `periods.csv` | `file, period_label, start_date, end_date, granularity` | Period for a file whose name cannot be parsed. |
| `alert_families_override.csv` | `alert_description, family` | Correct the suggested alert families. |

## Configuration (`config/config.yaml`)

Thresholds and layout overrides only, never alert text. Values are starting points, not truths.

| Key | Meaning | Example |
|---|---|---|
| `top_n` | Length of the top-N rankings | `top_n: 15` |
| `min_count_for_ranking` | Fewest occurrences for MTTA/MTTR rankings and classification | `min_count_for_ranking: 5` |
| `pareto_levels` | Cumulative shares reported | `pareto_levels: [0.5, 0.9]` |
| `quadrant_cut` | Where "frequent" and "slow" start | `quadrant_cut: p75` |
| `min_abs_change_per_30d` | Smallest count change (per 30 days) that counts as movement | `min_abs_change_per_30d: 5` |
| `min_rel_change` | Smallest relative change that counts | `min_rel_change: 0.3` |
| `min_abs_change_minutes` | Smallest time change that counts | `min_abs_change_minutes: 10` |
| `kpi_flat_tolerance` | Scoreboard changes below this are "flat" | `kpi_flat_tolerance: 0.03` |
| `mtta_missing_warn_share` | Warn when MTTA is missing on more than this share of a period's alerts | `mtta_missing_warn_share: 0.4` |
| `watch` | Local platform: seconds between scans of the input folder, seconds a file must stay unchanged before it is read, and how many of the latest periods the automatic compare covers | `watch: {poll_seconds: 5, settle_seconds: 10, compare_last: 3}` |
| `trend_flat_pct_per_30d` | Trend slope (% of mean per 30 days) below which a trend is flat | `trend_flat_pct_per_30d: 3` |
| `trend_alpha` | Kendall p-value needed for a trend | `trend_alpha: 0.1` |
| `chronic` | Chronic offender: presence share and top-N share | `chronic: {presence: 0.8, top_share: 0.6}` |
| `robust_z_threshold` | Anomaly threshold (robust z) | `robust_z_threshold: 4` |
| `min_history_periods` | Prior periods needed before flagging anomalies | `min_history_periods: 5` |
| `min_periods_for_direction` | Periods needed for a trend direction | `min_periods_for_direction: 4` |
| `min_periods_for_trend_test` | Periods needed for a tested trend | `min_periods_for_trend_test: 8` |
| `prefer_granularity` | Months fully covering a quarter: which forms the trend series (`finest` or `coarsest`). No file is ever dropped. | `prefer_granularity: coarsest` |
| `severity_mix_min_share` | Minority severity share that flags a mixed alert | `severity_mix_min_share: 0.1` |
| `top_k_flags` | Most anomalies listed | `top_k_flags: 30` |
| `alias_suggestion_threshold` | Similarity for alias suggestions | `alias_suggestion_threshold: 0.9` |
| `targets` | MTTA/MTTR targets in minutes | `targets: {mtta_minutes: 15, mttr_minutes: 120}` |
| `priority_weights` | Weights of the priority score components | `priority_weights: {burden: 0.5, high_volume: 0.2, persistence: 0.2, trend: 0.1}` |
| `confidence` | Count and periods for High/Medium confidence | `confidence: {high_count: 50, high_periods: 6, medium_periods: 3}` |
| `what_if` | Alerts and reduction used in what-if figures | `what_if: {top_alerts: 3, reduction: 0.3}` |
| `isolation_forest` | Rows needed and expected share of unusual rows | `isolation_forest: {min_rows: 100, contamination: 0.03}` |
| `ml` | Switch and settings for families and forecast | `ml: {enabled: false, ...}` |
| `sheet_names` | Exact sheet names when automatic matching fails | `sheet_names: {frequency: "Freq & Resp", breakdown: null}` |
| `header_row` | Header row (1-based) when detection fails | `header_row: {frequency: 12, breakdown: null}` |
| `column_aliases` | Extra header texts accepted for a column | `column_aliases: {mean_mtta_minutes: ["Avg MTTA"]}` |
| `file_prefix` | File name prefix before `_<period>_<year>` | `file_prefix: operational_incident_report` |
| `fiscal_year_start_month` | Month that starts Q1 | `fiscal_year_start_month: 7` |
| `duration_unit` | Unit of the MTTA/MTTR numbers | `duration_unit: seconds` |
| `open_questions` | Answers to the open questions; `default` ones are listed as caveats | `targets: {answer: confirmed, ...}` |

`config/families.yaml` holds the keyword families used when there are fewer than 30 distinct alerts.

## Privacy and offline use

- The tool makes no network calls: sockets are disabled at startup and tests prove it. To check yourself, turn Wi-Fi off and run `run`; it must work the same.
- It refuses input or output folders inside this project. Keep workbooks and reports in a folder such as `~/alert_data`.
- Anything a Claude Code session reads or prints is sent to the model provider. Do not ask Claude Code to open the workbooks or the reports, and do not paste `summary.md`, `panel.csv` or `results.xlsx` into it. `inspect.txt` and `diagnostics.txt` contain structure only, but read them before pasting.
- Claude Code's own settings (telemetry off, deny rules, sandbox) are in `.claude/settings.json`. They reduce the chance of a leak; they do not replace keeping the data out of the session.

## Development

Synthetic data only: `uv run --no-sync python tests/make_synthetic.py --out tests/data/synthetic` (add `--variant`, `--sentinel`
or `--overlap`). Synthetic files use the prefix `synthetic_incident_report` so they can never be confused with real ones.
