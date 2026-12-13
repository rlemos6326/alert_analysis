# Alert analysis spec: offline and confidential

Detailed spec for section 20. `CLAUDE.md` is the entry point. Section numbers are global across `CLAUDE.md` and the files in `docs/`.

## 20. Offline and confidential

The alert workbooks are confidential. The tool must never send any of their contents, or anything derived from them, to the internet, to Anthropic or to any other party. This is a hard requirement, not a preference.

### 20.1 Runtime: no network, no subprocesses
- The package must not import or call: `requests`, `urllib.request`, `urllib3`, `http.client`, `httpx`, `aiohttp`, `websockets`, `ftplib`, `smtplib`, `telnetlib`, `xmlrpc`, `paramiko`, `boto3`, `webbrowser`, `subprocess`, `os.system`, `os.popen`, `pip` or any cloud SDK. The only allowed `socket` use is inside `net_guard.py`, to disable it.
- `net_guard.install()` is the first call in `cli.main()`. It replaces `socket.socket.connect`, `socket.socket.connect_ex`, `socket.create_connection` and `socket.getaddrinfo` with functions that raise `RuntimeError("Network access is disabled by design.")`.
- Approved exception (user decision, 2026-10-30): the local web UI (`serve`, section 21) calls `net_guard.install(allow_loopback=True)`. That mode accepts only `127.0.0.1`, `::1`, `localhost` and Unix-domain sockets, and still raises for every other address, including `0.0.0.0` and "all interfaces". No other command may use it, and the default `install()` stays fully blocked.
- Second approved exception (user decision, 2026-10-30): `serve --share` accepts connections from other machines on the internal network. Listening is not outbound access, so `net_guard` still blocks every non-loopback connect and name lookup. Shared mode requires a login (21.6), an IP-literal `--host`, and is off unless `--share` is given.
- No telemetry, update checks, license checks or crash reporting. Never use scikit-learn `fetch_*` dataset loaders or anything that downloads. Use `n_jobs=1` everywhere.
- openpyxl: load workbooks with `keep_links=False`, and never follow hyperlinks or external links in cells.
- matplotlib uses the `Agg` backend and bundled fonts only. Do not open a browser or viewer; print the output path instead.
- Dependencies are pinned and installed by the user with `pip install -e ".[dev]"`. Nothing may download code or data at import or run time. Ask before adding any dependency.

### 20.2 Where data and outputs live
- Project root = the folder that holds `pyproject.toml`. `paths.py` resolves symlinks and refuses, with a clear message, any `--input` or `--out` inside the project root, or an `--out` equal to or inside `--input`. Exception: a folder that contains `SYNTHETIC_DATA.txt`, which only `make_synthetic.py` writes. `selftest` uses the system temp folder.
- `config/config.yaml` holds layout overrides and thresholds, never alert text. Files that contain alert text (`aliases.csv`, `interventions.csv`, `periods.csv`) are read from the input folder, never from the project.
- Raw workbooks are opened read-only and never copied into the project.

### 20.3 What may be printed, logged or written
- Terminal output, logs, errors and `inspect.txt` / `diagnostics.txt` carry structure only (file names, sheet names, row numbers, cell addresses, column names, counts), as in 19.3.
- Library exceptions can contain cell text (a `KeyError` carries the missing key, a `ValueError` carries the bad value). The top-level handler prints only the exception type plus a message from the tool's own error classes. For anything else it prints the type, the source file and line, and "details withheld". `--verbose-local` may print values to the terminal only, never to a file.
- `summary.md`, `report.html`, `results.xlsx`, `panel.csv` and the charts do contain alert text. They exist for the user alone and are written only to `--out`.
- `report.html` is one self-contained file: inline CSS, images as base64 data URIs, no `<script src>`, `<link href>`, `@import`, remote `<img>` or `url(http...)`.

### 20.4 For the person running it (put this in the README)
- Run the tool in your own terminal, not inside a Claude Code session. Keep the workbooks and the reports in a folder outside the project, such as `~/alert_data`.
- Anything a Claude Code session reads or prints is sent to the model provider. Do not ask Claude Code to open the workbooks or the reports, and do not paste `summary.md`, `panel.csv` or `results.xlsx` into it. `diagnostics.txt` is structure only, but read it before pasting.
- To check the offline claim yourself, turn Wi-Fi off and run `python -m alert_analysis run ...`. It must work identically.
- Claude Code's own settings (telemetry off, deny rules, sandbox) are in `.claude/settings.json`. They reduce the chance of a leak. They do not replace keeping the data out of the session.

### 20.5 Tests (all required)
- **Source scan**: walk the AST of every file under `src/` and fail on any forbidden import or call from 20.1, and on any `http://` or `https://` string in the code.
- **Socket guard**: after `net_guard.install()`, attempts to connect, resolve a name or create a connection raise `RuntimeError`. In `allow_loopback=True` mode, loopback connects work and every other host, including `0.0.0.0` and `None`, still raises. `python -m alert_analysis selftest` passes with the guard on.
- **Offline run**: run the full pipeline on synthetic data with `socket.socket` patched to fail the test on any use, and assert the outputs are complete.
- **HTML scan**: `report.html` contains no `http://`, `https://`, `<script src`, `<link` or `@import`.
- **Path guard**: `inspect`, `run` and `diagnose` refuse an input or output path inside the project root, refuse `--out` inside `--input`, and accept a folder holding `SYNTHETIC_DATA.txt`.
- **Sentinel leak test** (19.5), plus a case where a library exception carries the sentinel (for example a missing column named with it) and the sentinel must not reach the terminal or any log.
