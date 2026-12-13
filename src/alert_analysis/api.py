"""Local HTTP API for the platform (section 21). Serves this machine only; nothing here reaches out.

By default it is loopback-only with no login. With an `Auth` (the `serve --share` mode, section 21.6) other machines may
connect, but every data endpoint and report needs a login, a present Origin must match the Host, and writes need an Origin.

Safeguards: requests must carry a loopback Host header (blocks DNS rebinding), a present Origin header must be
loopback too, no CORS is enabled, reports are served only from inside the store's reports folder, and every response
carries a Content-Security-Policy that forbids loading anything from another origin.
"""

import asyncio
import json
import logging
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from alert_analysis.auth import COOKIE, SESSION_SECONDS, Auth
from alert_analysis.errors import ToolError
from alert_analysis.orchestrator import REPORTS, Orchestrator
from alert_analysis.store import RUN_KINDS, Store

log = logging.getLogger(__name__)
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
CSP = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'self'"
SORTS = {"total_count", "latest_count", "weighted_mttr_minutes", "burden_mttr_min", "high", "alert_key"}


class RunRequest(BaseModel):
    """A manual run: its kind and, for compare and patterns, the period labels."""

    kind: str
    labels: list[str] = []


class LoginRequest(BaseModel):
    """Login form."""

    user: str
    password: str


OPEN_PATHS = {"/api/health", "/api/login", "/api/me"}


def _host_only(value: str) -> str:
    if value.startswith("["):
        return value.split("]")[0] + "]"
    return value.split(":")[0]


def _origin_ok(origin: str) -> bool:
    return _host_only(origin.split("://", 1)[-1]) in LOOPBACK_HOSTS


def create_app(store: Store, orchestrator: Orchestrator, root: Path, on_start: Callable[[], None] | None = None,
               on_stop: Callable[[], None] | None = None, static_dir: Path | None = None, auth: Auth | None = None) -> FastAPI:
    """Build the API. `on_start` and `on_stop` start and stop the watcher and worker threads."""
    app = FastAPI(title="Alert analysis (local)", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=_lifespan(on_start, on_stop))
    reports = (root / REPORTS).resolve()
    app.state.stopping = False  # set by `serve` on Ctrl+C so open status streams end instead of holding the server

    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        path = request.url.path
        request.state.user = None
        if auth is None:
            if _host_only(host) not in LOOPBACK_HOSTS or (origin is not None and not _origin_ok(origin)):
                return JSONResponse({"error": "local requests only"}, status_code=403)
        else:
            if not auth.ip_allowed(request.client.host if request.client else None):
                return JSONResponse({"error": "this address is not allowed"}, status_code=403)
            if origin is not None and origin.split("://", 1)[-1] != host:
                return JSONResponse({"error": "cross-origin request refused"}, status_code=403)
            if request.method not in ("GET", "HEAD") and origin is None:
                return JSONResponse({"error": "cross-origin request refused"}, status_code=403)
            request.state.user = auth.user_for(request.cookies.get(COOKIE))
            if request.state.user is None and (path.startswith("/reports/") or (path.startswith("/api/") and path not in OPEN_PATHS)):
                return JSONResponse({"error": "login required"}, status_code=401)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/me")
    def me(request: Request) -> dict:
        return {"auth_required": auth is not None, "user": request.state.user}

    @app.post("/api/login")
    def login(body: LoginRequest, request: Request) -> Response:
        if auth is None:
            raise HTTPException(404, "login is not enabled")
        ip = request.client.host if request.client else "unknown"
        try:
            token = auth.login(body.user.strip(), body.password, ip)
        except PermissionError as error:
            log.warning("login blocked for %s: too many failures", ip)
            raise HTTPException(429, str(error)) from None
        if token is None:
            log.warning("failed login for user '%s' from %s", body.user.strip()[:32], ip)
            raise HTTPException(401, "wrong user name or password")
        log.info("login: %s from %s", body.user.strip().lower(), ip)
        response = JSONResponse({"user": body.user.strip().lower()})
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="strict", secure=auth.secure_cookie, path="/")
        return response

    @app.post("/api/logout")
    def logout(request: Request) -> Response:
        if auth is not None:
            auth.logout(request.cookies.get(COOKIE))
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/")
        return response

    def snapshot() -> dict:
        runs = store.runs(limit=200)
        counts: dict[str, int] = {}
        for run in runs:
            counts[run["status"]] = counts.get(run["status"], 0) + 1
        return {"run_counts": counts, "latest_run_id": runs[0]["id"] if runs else None,
                "files_present": len(store.files(present_only=True)), "latest_file_event": (store.file_events(1) or [{}])[0].get("id")}

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/api/status")
    def status() -> dict:
        return snapshot()

    @app.get("/api/status/stream")
    async def status_stream(request: Request, interval: float = Query(2.0, ge=0.05, le=60), limit: int = Query(0, ge=0)) -> StreamingResponse:
        """Server-sent events: the status snapshot, then again whenever it changes. `limit` > 0 ends the stream after that many events."""

        async def events():  # type: ignore[no-untyped-def]
            last, sent = None, 0
            while not app.state.stopping and not await request.is_disconnected():
                current = snapshot()
                if current != last:
                    last, sent = current, sent + 1
                    yield f"data: {json.dumps(current)}\n\n"
                    if limit and sent >= limit:
                        return
                await asyncio.sleep(min(interval, 0.5))

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.get("/api/files")
    def files() -> list[dict]:
        return store.files()

    @app.get("/api/files/events")
    def file_events(limit: int = Query(100, ge=1, le=1000)) -> list[dict]:
        return store.file_events(limit)

    @app.get("/api/periods")
    def periods() -> dict:
        aset = orchestrator.analysis_set()
        return {"labels": aset.labels,
                "combined_from_months": [{"label": q.label, "files": names} for q, names in aset.combined],
                "superseded_month_files": aset.superseded, "stored": store.alert_periods()}

    @app.get("/api/runs")
    def runs(limit: int = Query(50, ge=1, le=500), kind: str | None = None) -> list[dict]:
        if kind is not None and kind not in RUN_KINDS:
            raise HTTPException(422, f"kind must be one of {list(RUN_KINDS)}")
        return store.runs(limit, kind)

    @app.get("/api/runs/{run_id}")
    def run(run_id: int) -> dict:
        found = store.run(run_id)
        if found is None:
            raise HTTPException(404, "no such run")
        return found

    @app.get("/api/runs/{run_id}/files")
    def run_files(run_id: int) -> list[dict]:
        found = store.run(run_id)
        if found is None:
            raise HTTPException(404, "no such run")
        folder = _inside_reports(reports, found["out_dir"]) if found["out_dir"] else None
        if folder is None or not folder.is_dir():
            return []
        return [{"path": f"{found['out_dir']}/{p.relative_to(folder).as_posix()}", "size": p.stat().st_size}
                for p in sorted(folder.rglob("*")) if p.is_file()]

    @app.post("/api/runs", status_code=202)
    def create_run(request: RunRequest, http: Request) -> dict:
        log.info("run requested: %s by %s", request.kind, http.state.user or "local user")
        try:
            run_id = orchestrator.enqueue_manual(request.kind, request.labels)
        except ToolError as error:
            raise HTTPException(422, str(error)) from None
        if run_id is None:
            raise HTTPException(409, "an identical run is already waiting")
        return {"id": run_id}

    @app.get("/api/alerts")
    def alerts(q: str = "", period: str | None = None, sort: str = "burden_mttr_min", descending: bool = True,
               limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)) -> dict:
        if sort not in SORTS:
            raise HTTPException(422, f"sort must be one of {sorted(SORTS)}")
        items = store.alert_summaries(q, period)
        items.sort(key=lambda r: r["alert_key"])
        if sort == "alert_key":
            if descending:
                items.reverse()
        else:
            known = sorted((r for r in items if r[sort] is not None), key=lambda r: r[sort], reverse=descending)
            items = known + [r for r in items if r[sort] is None]
        return {"total": len(items), "items": items[offset:offset + limit]}

    @app.get("/api/alerts/{alert_key:path}")
    def alert(alert_key: str) -> dict:
        series = store.alert_series(alert_key)
        if not series:
            raise HTTPException(404, "no such alert")
        return {"alert_key": alert_key, "description": series[-1]["description"], "series": series}

    @app.get("/reports/{path:path}")
    def report_file(path: str) -> Response:
        target = _inside_reports(reports, path)
        if target is None or not target.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(target)

    if static_dir is not None and static_dir.is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    return app


def _inside_reports(reports: Path, relative: str) -> Path | None:
    """Resolve a path under the reports folder; None if it escapes it (traversal, absolute paths, symlinks)."""
    if not relative or "\x00" in relative:
        return None
    target = (reports / relative).resolve()
    return target if target == reports or reports in target.parents else None


def _lifespan(on_start: Callable[[], None] | None, on_stop: Callable[[], None] | None):  # type: ignore[no-untyped-def]
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_: FastAPI):  # type: ignore[no-untyped-def]
        if on_start:
            on_start()
        try:
            yield
        finally:
            if on_stop:
                on_stop()

    return lifespan
