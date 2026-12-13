# Commands

Run all commands from the project folder with the virtual environment active (`source .venv/bin/activate`).
Keep real input workbooks and all outputs outside the project folder, for example:

```bash
export ALERT_DATA=~/alert_data/in ALERT_OUT=~/alert_data/out
```

| Command | What it does |
|---|---|
| `python -m alert_analysis inspect --input "$ALERT_DATA" --out "$ALERT_OUT"` | Checks the structure of your workbooks (sheets, columns, periods) without analyzing them. |
| `python -m alert_analysis run --input "$ALERT_DATA" --out "$ALERT_OUT/<name>"` | Runs the full analysis on all workbooks: metrics, trends, anomalies, recommendations, charts and reports. |
| `python -m alert_analysis run ... --only frequency` (or `breakdown`) | Runs the full analysis for just one of the two sheets. |
| `python -m alert_analysis compare --input "$ALERT_DATA" --a Q1_2026 --b Q2_2026 --out "$ALERT_OUT/<name>"` | Compares two periods in a management dashboard (HTML, PDF, Excel). |
| `python -m alert_analysis compare --input ~/alert_data/q3 --a Q1_2026 --b Q2_2026 --c Q3_2026 --out "$ALERT_OUT/compare-Q1-Q2-Q3"` | Compares three (or more) periods side by side in one dashboard, with each step (Q1 to Q2, Q2 to Q3) analyzed. `--c` accepts several labels. |
| `python -m alert_analysis patterns --input "$ALERT_DATA" --a Q1_2026 --b Q2_2026 --out "$ALERT_OUT/<name>"` | Finds correlations and patterns across alerts in each period, compares them, and lists frequent-and-slow alerts. |
| `python -m alert_analysis patterns --input "$ALERT_DATA" --a Q1_2026 --b Q2_2026 --c Q3_2026 --out "$ALERT_OUT/patterns-Q1-Q3"` | Three or more periods: per-period analysis, each consecutive pair compared (Q1→Q2, Q2→Q3), a chart of how each correlation moves across all periods, and alerts that are frequent and slow in every period. |
| `python -m alert_analysis patterns ... --a July_2026` (no `--b`) | Does the same pattern analysis for a single period on its own. |
| `python -m alert_analysis patterns --input ~/alert_data/q3 --a Q3_2026 --out "$ALERT_OUT/patterns-Q3"` | Pattern analysis for Q3 alone. |
| `python -m alert_analysis combine --input <Jul.xlsx> <Aug.xlsx> <Sep.xlsx> --out <folder>` | Combines three monthly workbooks into one quarterly workbook, for example `operational_incident_report_Q3_2026.xlsx`. Never overwrites a file. |
| `python -m alert_analysis serve --input "$ALERT_DATA" --store ~/alert_data/store` | Local platform: watches the input folder, runs inspect, run, compare and patterns automatically when files appear or change, keeps results in a local SQLite store and serves them on `127.0.0.1:8765` (this machine only; `--port` changes the port). Runs only while the command is running; stop it with Ctrl+C. The store folder must be outside the project and the input folder. Open the address in your browser for the dashboard (needs the one-time front-end build below). |
| `python -m alert_analysis adduser --store ~/alert_data/store --user asha.k` | Create a login for teammates (asks for the password; run again to reset it). Also `removeuser --user NAME` and `listusers`. |
| `python -m alert_analysis serve --input "$ALERT_DATA" --store ~/alert_data/store --share --host 0.0.0.0 --allow 10.20.30.0/24` | Same platform, but teammates on your network open `http://<your-machine>:8765` and sign in. Needs at least one `adduser` first. `--allow` limits who can connect; add `--tls-cert FILE --tls-key FILE` for HTTPS. Everyone who logs in has full access. |
| `python -m alert_analysis diagnose --input "$ALERT_DATA" --out "$ALERT_OUT"` | Runs each stage until one fails and writes a privacy-safe `diagnostics.txt` you can share. |
| `python -m alert_analysis selftest` | Runs the whole pipeline on built-in synthetic data to check the tool works. |
| `python tests/make_synthetic.py --out tests/data/synthetic` | Generates synthetic example workbooks for testing. |
| `pytest -q` | Runs the automated test suite. |

## Example: build Q3 from monthly files and report on Q1 to Q3

```bash
export ALERT_DATA=~/alert_data/in ALERT_OUT=~/alert_data/out
mkdir -p ~/alert_data/q3
python -m alert_analysis combine --input "$ALERT_DATA"/operational_incident_report_{July,August,September}_2026.xlsx --out ~/alert_data/q3
cp "$ALERT_DATA"/operational_incident_report_Q{1,2}_2026.xlsx ~/alert_data/q3/   # plus aliases.csv / interventions.csv if you use them
python -m alert_analysis inspect --input ~/alert_data/q3 --out "$ALERT_OUT"
python -m alert_analysis run --input ~/alert_data/q3 --out "$ALERT_OUT/q3-run"
python -m alert_analysis compare --input ~/alert_data/q3 --a Q1_2026 --b Q2_2026 --c Q3_2026 --out "$ALERT_OUT/compare-Q1-Q2-Q3"
python -m alert_analysis patterns --input ~/alert_data/q3 --a Q3_2026 --out "$ALERT_OUT/patterns-Q3"
```

The combined folder must not also hold the monthly files, or overlap detection keeps only one granularity.

## Local platform: one-time front-end build

```bash
cd ~/projects/alert_analysis/frontend && npm install && npm run build && cd ..
python -m alert_analysis serve --input ~/alert_data/in --store ~/alert_data/store
# then open http://127.0.0.1:8765 in your browser
```

Run the build again only after the front-end source changes. `serve` works without it (API and `/reports/...` only).

## Options

- `--config <file>`: use a different config file (all commands except `selftest`).
- `--verbose-local` (placed before the command): prints error details to your terminal only, never to a file.

## Notes

- Period labels (`--a`, `--b`, `--c`) come from the file names, for example `Q1_2026` or `July_2026`.
- `patterns` accepts one or more periods (consecutive pairs are compared), `compare` two or more, and `run` takes every workbook in the folder.
- `--config <file>` and `--verbose-local` apply to every command, as listed under Options.
- Output folders must be outside the project and outside the input folder.
- MTTA coverage: rows without an MTTA are left out of the weighted MTTA (never counted as 0). `run` warns in the data-quality section when MTTA is missing on more than `mtta_missing_warn_share` (default 0.25) of a period's alerts, and both `compare` dashboards show an "MTTA coverage" table with an explanation. Compare MTTA across periods only where coverage is similar; MTTR has a value for every alert.


# 1. Create a login per teammate (it prompts for the password, minimum 10 characters)
python -m alert_analysis adduser --store ~/alert_data/store --user asha.k

# 2. Start in shared mode
python -m alert_analysis serve --input ~/alert_data/in --store ~/alert_data/store \
  --share --host 0.0.0.0 --allow 10.20.30.0/24

• Teammates open  http://<your-machine-ip>:8765  and sign in.
• Replace  10.20.30.0/24  with your team's subnet or IPs.
• You can also use  removeuser  and  listusers .
• Restart  serve  and hard-reload the browser to pick up the new frontend.

What it does:

• Login: the password is stored as a salted hash, and sessions last 12 hours.
• Access control: reports and data need a login, and a request from another origin is refused.
• Failed logins: five wrong attempts lock that IP or user for five minutes.
• Default: without  --share , nothing changes. It stays loopback-only with no login.

Before you use it:

• Without  --tls-cert  and  --tls-key , passwords and reports travel unencrypted. The server logs a warning. That is acceptable only on a network you trust.
• Without  --allow , any machine that can reach the port can try to log in. I recommend setting it.
• You'd create the HTTPS certificate yourself with  openssl  in your terminal, since the tool runs no subprocesses.
• Reports contain alert text, so only give logins to people cleared to see it.

I recorded this as a second exception to the offline rule in  CLAUDE.md ,  docs/spec-privacy.md  and  docs/spec-platform.md  (section 21.6).  README.md  and  COMMANDS.md  are updated too.
how to find my machine ip?
On macOS, run this in your terminal:

ipconfig getifaddr en0

•  en0  is usually Wi-Fi. If it prints nothing, you're probably on a wired connection, so try  ipconfig getifaddr en1 .
• To see all addresses, run  ifconfig | grep "inet " | grep -v 127.0.0.1 . Use the one on your office or VPN network, usually starting with  10. ,  172.16–31.  or  192.168. .
• You can also look in System Settings → Wi-Fi → Details (or Network).

Teammates then open  http://<that-ip>:8765 .

•  --allow : use that IP's subnet (for example  10.20.30.0/24  if your IP is  10.20.30.5 ).
• Reachability: teammates must be on the same network or VPN, and the macOS firewall may ask you to allow incoming connections for Python the first time. Click Allow.
• Changing IP: the address can change when you switch networks or reconnect, so re-check it if teammates can't connect.
how to find my subnet ip?
Run this in your terminal:

ipconfig getifaddr en0; ipconfig getoption en0 subnet_mask

## To run. locally:

python -m alert_analysis serve --input ~/alert_data/in --store ~/alert_data/store
http://127.0.0.1:8765

For "run" on only one workbook, e.g. October 2026: python -m alert_analysis run --input ~/alert_data/in/operational_incident_report_October_2026.xlsx --out ~/alert_data/out/october-only