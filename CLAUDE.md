# Alert Analysis Pipeline

## 1. Mission

Build a reproducible Python tool that ingests the periodic (monthly and/or quarterly) alert Excel exports, analyzes them, and produces charts, tables and written insights that help the team:

1. Reduce the number of alerts: absolute count per alert, and in total, split by HIGH and LOW.
2. Reduce MTTA (mean time to acknowledge).
3. Reduce MTTR (mean time to repair/resolve).

Every output should help answer two questions: **"what should we fix first?"** and **"is what we already did working?"** Descriptive statistics alone are not the goal. The goal is prioritized, evidence-backed actions plus tracking of change over time.

Stack: Python 3.10+, pandas, numpy, scikit-learn (only where it earns its place, see section 9). Supporting libraries allowed: openpyxl (Excel I/O), matplotlib (charts), scipy (already a scikit-learn dependency), PyYAML (config), pytest. Ask before adding anything else.

## 2. Input data

Each period (a month or a quarter) is one workbook containing both sheets below. The input is several such workbooks, named `operational_incident_report_<period>_<year>.xlsx`, for example `operational_incident_report_Q1_2026.xlsx`, `..._Q2_2026.xlsx`, `..._July_2026.xlsx`, `..._September_2026.xlsx`. Quarters and months are mixed and months can be missing (section 4.2).

**Sheet "Alert Frequency & Response"**

| Column | Type | Meaning |
|---|---|---|
| alert_description | text | Identifies the alert. This is the key. |
| frequency_count | numeric | Number of times the alert fired in the period |
| mean_mtta_minutes | numeric | Mean time to acknowledge, in minutes |
| mean_mttr_minutes | numeric | Mean time to repair/resolve, in minutes. Measured from alert creation to resolution (confirmed), so MTTR already includes MTTA. |

**Sheet "Alert Breakdown"**

| Column | Type | Meaning |
|---|---|---|
| alert_description | text | Same key as above |
| HIGH | numeric | Count of HIGH alerts in the period |
| LOW | numeric | Count of LOW alerts in the period |
| Total Alerts | numeric | HIGH + LOW |

The input workbooks are read-only. Never modify or overwrite them.

## 3. Decisions and open questions

**Confirmed by the user (treat as requirements)**

| Topic | Decision |
|---|---|
| MTTR clock | MTTR includes MTTA. It is the end-to-end time from alert creation to resolution. Repair-only time is `MTTR - MTTA`. Never add them. |
| Period total | There is no separate control total to find. A period's total is `sum(frequency_count)`, computed from the data. Compare it with `sum(total_alerts)` from the breakdown sheet (section 5). |
| Input files | One workbook per period, both sheets inside, named `operational_incident_report_<period>_<year>.xlsx`. Known so far: Q1_2026, Q2_2026, July_2026, September_2026 (quarters and months mixed, August missing). Later files follow the same pattern. |
| Data access | The real workbooks are confidential and will never be shared with you: no files, screenshots, redacted copies or example values. Never ask for them. Build and test on synthetic data only; the user runs the tool locally on the real files. Follow section 19. |
| Offline | The tool must never send data to the internet, to Anthropic or anywhere else. Non-negotiable. Follow section 20. |

**Still open.** Ask early. Proceed with the default meanwhile, record the answers in `config/config.yaml`, and list any unanswered ones in the report's caveats section.

| # | Question | Default assumption |
|---|---|---|
| 1 | Does `frequency_count` equal `Total Alerts` for every individual alert, or only in sum? | Expect equality per alert and warn on each mismatch; a difference in the sums is a warning that shows both numbers |
| 2 | Do the workbooks contain other sheets or notes the loader should ignore? | Ignore any sheet not named in section 2, and log which ones were ignored |
| 3 | Do HIGH/LOW mean severity or priority? | Severity, HIGH being more urgent |
| 4 | Are there MTTA/MTTR targets? | None. Target-based flags stay off until set. |
| 5 | Are quarters calendar quarters (Q1 = Jan to Mar)? | Yes. `fiscal_year_start_month` in config shifts them. |
| 6 | Will a monthly file ever overlap a quarterly one (for example a March file plus Q1)? | Detect and refuse to double count (4.3) |

Real files cannot be inspected during development, so every layout assumption must be configurable and diagnosable (section 19). Ask only questions the user can answer from memory. Never ask for data.

## Where the detailed spec lives

Section numbers are global across this file and the files in `docs/`, so "section 5" or "8.2" always means the same thing. Read the spec file for the phase you are about to start. Do not work from the summary alone.

| File | Sections | Read it for |
|---|---|---|
| `docs/spec-ingestion.md` | 4 Ingestion, 5 Data quality report | Phase 1: loader, periods, aliases, panel, validation |
| `docs/spec-analysis.md` | 6 Frequency and response, 7 Breakdown, 8 Cross-period | Phases 2 to 4: metrics, rankings, trends, anomalies |
| `docs/spec-insights-outputs.md` | 9 ML scope, 10 Recommendations, 11 Visualizations, 12 Outputs | Phases 5 and 6, and any time you draw a chart |
| `docs/spec-blind-build.md` | 19 Building without real data | Phase 1, and whenever you touch the loader, errors, logs or diagnostics |
| `docs/spec-privacy.md` | 20 Offline and confidential | Phase 1, and whenever you touch I/O, paths, dependencies, logging or HTML output |
| `docs/spec-platform.md` | 21 Local datastore, watcher and web UI | The `serve` platform: store, watcher, API, React/Vite front end |

Testing and acceptance (section 16) is in this file because it applies to every phase.

## 13. Layout

```text
alert_analysis/
  CLAUDE.md                 # entry point: core rules, decisions, build order
  docs/                     # detailed spec files (see the spec map above)
  pyproject.toml            # dependencies + dev extras (pytest)
  .claude/settings.json     # deny rules, telemetry off, sandbox (section 20). Do not edit without asking.
  config/config.yaml        # layout and thresholds only, never alert text
  config/families.yaml      # keyword families (fallback for 9.1)
  src/alert_analysis/
    __init__.py
    __main__.py
    cli.py
    net_guard.py            # blocks sockets at startup (section 20)
    paths.py                # refuses data or output paths inside the project (section 20)
    config.py
    schema.py               # sheet/column names, constants
    ingest.py               # read Excel, locate sheets, validate, detect periods
    clean.py                # normalization, alert_key, aliases
    panel.py                # build the tidy panel
    metrics.py              # weighted stats, burden, Pareto, rankings, quadrants
    breakdown.py            # HIGH/LOW analysis
    trends.py               # movement, decomposition, trends
    anomalies.py
    ml.py                   # optional: families, IsolationForest, forecast
    recommend.py
    viz.py
    report.py               # summary.md, HTML, Excel
  tests/
    make_synthetic.py       # synthetic workbooks only
    data/                   # generated synthetic data, with a SYNTHETIC_DATA.txt marker
```

Real input workbooks, `aliases.csv`, `interventions.csv` and every report live **outside** this folder (section 20).

## 14. Setup, commands and config

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

python -m alert_analysis selftest                           # whole pipeline on synthetic data
python tests/make_synthetic.py --out tests/data/synthetic
pytest -q

# Run by the user, in their own terminal, on real files kept OUTSIDE the project folder:
export ALERT_DATA=~/alert_data/in ALERT_OUT=~/alert_data/out
python -m alert_analysis inspect  --input "$ALERT_DATA" --out "$ALERT_OUT"      # structure-only check
python -m alert_analysis run      --input "$ALERT_DATA" --out "$ALERT_OUT/2026-Q3"   # add --only frequency|breakdown
python -m alert_analysis diagnose --input "$ALERT_DATA" --out "$ALERT_OUT"      # privacy-safe failure report
```

Claude Code runs only `selftest`, `make_synthetic.py` and `pytest`. It never runs `inspect`, `run` or `diagnose` on real data, and never needs to see it.

`config/config.yaml` holds every threshold and every layout override. The defaults are listed in Appendix A of `docs/spec-analysis.md`. They are starting points, not truths; never hard-code them.

## 15. Engineering conventions

- Type hints everywhere and docstrings on public functions. Small pure functions: DataFrame in, DataFrame out, no global state.
- Vectorized pandas and numpy. No `iterrows` or row-wise `apply` for core math. Explicit dtypes. Division by zero returns NaN.
- Deterministic output: `random_state=42`, stable sorting (metric descending, then `alert_key` as the tie-breaker).
- Use `logging`, not `print`. Collect warnings into the report's data-quality section.
- Sheet and column names live only in `schema.py`. No hard-coded paths.
- Keep it simple. Add ML only as described in section 9. Pin dependency versions.
- No network calls, no subprocess calls. Real data and reports never live in the project folder (section 20).

## 16. Testing and acceptance

`tests/make_synthetic.py` writes realistic workbooks named like the real ones (`operational_incident_report_Q1_2026.xlsx`, `..._Q2_2026.xlsx`, `..._July_2026.xlsx`, `..._September_2026.xlsx` and a few more), each holding both sheets, with a header offset and a "Total" row, in a folder that also holds `SYNTHETIC_DATA.txt`. Planted patterns:
a steadily rising alert, a steadily falling alert, a one-off count spike, an MTTR jump, an alert new in the latest period, an alert that disappears, a renamed alert (alias), a mixed-severity alert, a duplicate row, a missing month between two files, and one period where `sum(frequency_count)` differs from `sum(total_alerts)`. A separate overlap case adds a monthly file inside a quarterly file's dates.

Tests must cover:
- Ingestion: schema tolerance, header offset, totals row removed, bad values handled, period parsing for every pattern in 4.2 (Q1 to Q4, full and abbreviated month names, "Sept"), gap detection, overlap handling.
- Math: weighted means match hand-computed values; weighted end-to-end time equals weighted MTTR, and repair-only time is weighted MTTR minus weighted MTTA; `rate + mix == delta M` to 1e-9; count decomposition sums to `delta_total`.
- Rankings: correct order and the min-count rule.
- Trends and anomalies: planted trends get the right labels; the planted spike is flagged and stable series are not.
- Period totals: the total is `sum(frequency_count)`; a difference from `sum(total_alerts)` is reported with both numbers. Other reconciliation mismatches are reported.
- Privacy and offline: every test in 20.5 passes.
- Report smoke test: all files exist and are non-empty, and `summary.md` contains no "nan" strings.

**Done means**: tests pass, including the layout-variant matrix, the sentinel leak test (19.5) and the offline tests (20.5); a run on the synthetic data surfaces every planted pattern in `summary.md`; every chart opens; running twice produces identical `summary.md` and `results.xlsx` content.

## 17. Build order

Phase 0 (before writing any code): read this file and every file in `docs/` once, check the environment (Python version, what is installed in the active virtual environment), ask only the open questions in section 3 that the user can answer from memory without sharing data (use the defaults otherwise), then present a short plan and wait for approval. Do not look for real data anywhere on disk.

Before each phase, re-read the spec file listed for it in the spec map. Stop and show the user the output after each phase.
1. Skeleton, `net_guard.py` and `paths.py`, config with layout overrides, ingestion, panel, data-quality report, the `inspect`, `diagnose` and `selftest` commands, synthetic layout variants, tests (sections 19 and 20).
2. Sheet 1 metrics, rankings and charts.
3. Sheet 2 metrics and charts.
4. Cross-period: scoreboard, movement, decomposition, trends, anomalies.
5. Recommendations, `summary.md`, HTML and Excel outputs.
6. Optional ML: families, IsolationForest, forecast.
7. Interventions, polish, README.

## 18. Never do this

- Never average per-alert means without weighting by count.
- Never add MTTA to MTTR. MTTR is measured from alert creation and already includes MTTA; repair-only time is MTTR - MTTA.
- Never fill missing MTTA/MTTR with 0.
- Never sum monthly and quarterly files that cover the same dates.
- Never merge alert names by fuzzy matching without human approval.
- Never report percentage changes on tiny bases without the guards in 8.2.
- Never claim a trend, seasonality or forecast skill the data cannot support.
- Never state a cause. Describe patterns and hypotheses.
- Never hand-type a number into a narrative.
- Never modify raw data. Never make network calls, spawn subprocesses, or add a dependency that does.
- Never ask for real data, never look for it on disk, and never put alert text or cell values in errors, logs or diagnostic files (section 19).
- Never weaken or remove the offline guards, tests or `.claude/settings.json` rules (section 20).

## 20. Offline and confidential (non-negotiable)

Full rules in `docs/spec-privacy.md`. In short:
- At runtime the tool makes **zero network calls**: no telemetry, update checks, web fonts, CDN scripts or remote images. `net_guard.py` blocks sockets at startup, and tests prove it (20.5).
- Real workbooks and all reports stay **outside the project folder**. The tool refuses input or output paths inside it. Claude Code never reads, lists or requests them; it builds and tests on synthetic data only.
- Reports contain alert text, so they are for the user alone. Logs, errors and diagnostics contain structure only (section 19).
- One user-approved exception (2026-10-30): the local web UI (`serve`, section 21) may call `net_guard.install(allow_loopback=True)`, which allows this machine only (127.0.0.1, ::1, localhost). It is opt-in for `serve` alone; every other command and every other address stays blocked.
- Second user-approved exception (2026-10-30): `serve --share` (section 21.6) may listen for other machines on the user's internal network, but only with a login (at least one user), never by default, and outbound connections stay blocked. Do not weaken the login, the allow-list, the Origin rules or the loopback default.
