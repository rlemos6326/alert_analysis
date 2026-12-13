# Alert analysis spec: local datastore, watcher and web UI

Detailed spec for section 21. `CLAUDE.md` is the entry point. Section numbers are global across `CLAUDE.md` and the files in `docs/`.

## 21. Local datastore, watcher and web UI

Goal: a process the user starts (`python -m alert_analysis serve`) that watches the input folder, runs the existing commands on new files, stores run metadata, and serves dashboards and charts in a browser on this machine. Nothing leaves the machine (section 20).

### 21.1 Decisions (user-approved, 2026-10-30)
- Loopback sockets are allowed for `serve` only, through `net_guard.install(allow_loopback=True)` (20.1).
- Datastore: SQLite (standard library). No PostgreSQL, Docker, Redis or Celery.
- Front end: React + Vite from the start, because the user needs filtering, cross-run search, choosing periods to compare, drill-down and live status.
- The watcher runs only while the server runs. No background service.

### 21.2 Stack and build order
| # | Layer | Choice |
|---|---|---|
| 1 | Guard | `net_guard` loopback mode (done in phase 1) |
| 2 | Store | SQLite file under the store folder, outside the project |
| 3 | Watcher | Standard-library polling (`watcher.py`, config key `watch`); settle delay and SHA-256 so nothing runs twice. No `watchdog` package needed |
| 4 | Orchestrator | One in-process worker thread; calls the pipeline functions directly, never `subprocess` |
| 5 | API | FastAPI + uvicorn, host fixed to loopback, docs and CDN assets off |
| 6 | Front end | React + Vite, built locally, served by FastAPI as static files, no CDN, fonts or remote assets |

### 21.3 Rules
- Real input, the store and every report live outside the project folder (`paths.py` applies).
- The `files` and `runs` tables store file hashes, run status, timings, warning counts and output paths only. The `alerts` table (replaced after each successful full `run`) also holds alert text and per-period numbers so the UI can search across periods. It lives in the store folder, which `check_paths` keeps outside the project and the input folder.
- The API reads reports only from inside the store's output folder; path traversal is rejected.
- The server refuses any host that is not loopback, and `0.0.0.0` in particular.
- New dependencies are pinned. Python: `fastapi`, `uvicorn`; dev: `httpx` for API tests. Front end: `react`, `react-dom`, `vite`, `@vitejs/plugin-react`, plus a charting or table library only if needed. The user installs front-end packages in their own terminal (`npm install`) and builds once; nothing downloads at run time.
- Built front-end files must contain no `<script src>`, `<link href>` or `@import` pointing off-machine (checked by a test).

### 21.4 Phases (stop and show the user after each)
1. Guard and spec: loopback mode, tests, this file. **Done.**
2. Store and watcher: SQLite schema (`store.py`), polling scanner with hashing and settle logic (`watcher.py`), run queue; synthetic tests. **Done.**
3. Orchestrator (`orchestrator.py`, `jobs.py`): inspect, run, compare and patterns in-process on one worker thread, sharing the CLI's job functions. **Done.**
   - Each run gets a throwaway workspace of symlinks to the watched files (never modified); a complete month triple is combined into one quarterly workbook, and months of a quarter that has a real quarterly file are left out, so periods never overlap. The workspace is deleted afterwards.
   - A file change queues inspect, run, compare (latest `watch.compare_last` periods, needs 2+) and patterns (latest period). Identical queued runs are not duplicated; unchanged files queue nothing. If inspect fails, the rest of the batch is skipped.
   - Reports go to `<store>/reports/<id>-<kind>[-labels]` with a per-run `run_log.txt`. Failures store structure-only messages.
4. API (`api.py`, `serve.py`, `serve` command): **Done.**
   - Endpoints: `/api/status` and `/api/status/stream` (server-sent events), `/api/files`, `/api/files/events`, `/api/periods`, `/api/runs` (list, detail, files, POST for a manual run), `/api/alerts` (search, sort, paging) and `/api/alerts/{key}` (per-period series), `/reports/...`.
   - Guards: loopback Host and Origin only, no CORS, no interactive docs, a Content-Security-Policy that allows no other origin, reports served only from inside `<store>/reports` (traversal and escaping symlinks refused), `--host` must be loopback.
   - `serve --input <watched> --store <store folder> [--port 8765]` starts the watcher, the worker and the API in one process; runs left "running" by a stop are marked interrupted at start. Serves `frontend/dist` when it exists (phase 5).
5. React/Vite UI (`frontend/`): **Done.**
   - Tabs: Runs (filter by kind and status, new-run form with a period picker for compare and patterns, per-run files, dashboard preview), Alerts (search, period filter, sort, paging, drill-down drawer with per-period SVG line charts that leave gaps for missing values), Files (watched files and events). A header shows live status over the status stream.
   - No chart library: the charts are small SVG components, so the only dependencies are `react`, `react-dom`, `vite` and `@vitejs/plugin-react`, all pinned exactly.
   - `tests/test_frontend.py` checks the pins, that neither the source nor the build references another host, and that `serve` hands out the build with the security headers.
6. Docs: `COMMANDS.md`, README, the `serve` command, and the macOS-only manual start/stop note.

### 21.6 Sharing with teammates (user-approved, 2026-10-30)
Decision: a few internal users may open the UI from their own machines with a user name and password; everyone who logs in has full access (view, queue runs).
- Off by default. `serve --share --host 0.0.0.0` turns it on and refuses to start if no user exists. Without `--share` the loopback-only rules in 21.1 apply unchanged.
- Users live in the store (`users` table): `adduser`, `removeuser` and `listusers`, with `--store`. Passwords are typed at a prompt (never an argument), at least 10 characters, stored as salted scrypt hashes (standard library). Removing a user ends their session at the next request.
- Login sets an `HttpOnly`, `SameSite=Strict` cookie (`Secure` with HTTPS); sessions live in memory for 12 hours and end when the server stops. Five failed logins for an IP or a user name lock that key for five minutes.
- Every `/api/*` route (except `health`, `login`, `me`) and every `/reports/*` file needs a session. The static page itself holds no data. A present `Origin` must equal `Host`; writes must carry one.
- `--allow 10.20.30.0/24 10.20.30.7` limits which addresses may connect. `--tls-cert` and `--tls-key` (PEM files you create yourself, e.g. with `openssl` in your own terminal) turn on HTTPS. Without them passwords and reports travel unencrypted, which the server logs as a warning.
- `--host` must be an IP literal; names are never resolved. Outbound connections stay blocked.
- Logins, failed logins and run requests are logged (user name and address only, no alert data).
