# Installation and setup

Step-by-step setup for a new team member. For what the tool does and its options, see `README.md` and `COMMANDS.md`.

## 1. Prerequisites

- Python 3.10 or newer (`python3 --version`)
- Git
- Node.js 18 or newer, only if you want the browser dashboard (`serve`); `frontend/dist` is already included in the repo, so most people can skip it

## 2. Get the code

```bash
git clone https://github.com/<owner>/<repo>.git
cd <repo>
```

Private repo: sign in with a personal access token, SSH, or `gh auth login`.

## 3. Create the environment and install

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

Dependency versions are pinned in `pyproject.toml`.

## 4. Check the install (synthetic data only)

```bash
python -m alert_analysis selftest
pytest -q
```

`selftest` runs the whole pipeline on generated fake data. If it passes, the install works. No real data is needed.

## 5. Prepare your own data

- Keep your workbooks and all outputs **outside** the cloned folder. The tool refuses input or output paths inside the project.
- Name each workbook `operational_incident_report_<period>_<year>.xlsx`, for example `..._Q1_2026.xlsx` or `..._September_2026.xlsx`.
- Each workbook needs the sheets **Alert Frequency & Response** and **Alert Breakdown** (case does not matter). Other sheets are ignored.
- Do not keep two files for the same period (for example a revised copy next to the original) in the input folder.
- A monthly file inside a quarter that also has a quarterly file is left out, so dates are never counted twice.

```bash
mkdir -p ~/alert_data/in ~/alert_data/out
export ALERT_DATA=~/alert_data/in ALERT_OUT=~/alert_data/out
```

## 6. Run it

```bash
python -m alert_analysis inspect  --input "$ALERT_DATA" --out "$ALERT_OUT"            # structure-only check
python -m alert_analysis run      --input "$ALERT_DATA" --out "$ALERT_OUT/2026-Q3"    # full analysis
python -m alert_analysis diagnose --input "$ALERT_DATA" --out "$ALERT_OUT"            # privacy-safe failure report
```

Run `inspect` first. If a run fails, `diagnose` produces a report with structure only, so it is safe to share.

## 7. Datacenter charts (optional)

`dc_charts.py` draws charts from a `datacenter_alert_report_*.xlsx` file. That workbook is produced by a separate script, `pagerduty_dc_report.py`, which is **not** part of this repository.

```bash
python dc_charts.py /path/to/datacenter_alert_report_202611.xlsx
```

Charts and an `index.html` are written to `dc_charts_output/<workbook name>/`. Options: `--top-n`, `--max-dcs`, `--fix-n`, `--dc-fix-n`, `--out`.

## 8. Browser dashboard (optional)

See the "Local platform" section of `README.md` and `COMMANDS.md`. To rebuild the front end:

```bash
cd frontend && npm install && npm run build
```

## 9. Privacy rules

- The tool makes no network calls. Sockets are blocked at startup; the local dashboard is the only exception and allows this machine only.
- Reports contain alert text. Keep them private and out of the repository. `.gitignore` already excludes `*.xlsx` (except synthetic test data), `source data/` and `dc_charts_output/`.
- Never commit real workbooks, reports, `.env` files or tokens.

## Troubleshooting

| Problem | Fix |
|---|---|
| `no sheet matching 'Alert Breakdown'` | Rename the sheet to exactly "Alert Breakdown", or set `sheet_names.breakdown` in `config/config.yaml` |
| Error about two files for one period | Remove the duplicate or revised copy from the input folder |
| A month is missing from the analysis | A quarterly file for that quarter is probably present; monthly files inside it are skipped |
| Refuses an input or output path | Move it outside the project folder |
| `ModuleNotFoundError` | Activate the virtual environment and re-run `pip install -e ".[dev]"` |
