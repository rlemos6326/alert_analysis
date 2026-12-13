"""The `serve` command (section 21): watcher, worker and API in one process. Bound to this machine only unless `--share`
(section 21.6), which needs at least one user and serves a login page to other machines on the network."""

import ipaddress
import logging
import threading
from pathlib import Path

from alert_analysis import net_guard
from alert_analysis.api import create_app
from alert_analysis.auth import Auth, parse_allow
from alert_analysis.errors import ToolError
from alert_analysis.orchestrator import Orchestrator
from alert_analysis.paths import check_paths
from alert_analysis.store import Store
from alert_analysis.watcher import FolderScanner, watch

log = logging.getLogger(__name__)
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def require_loopback(host: str) -> None:
    """Refuse any bind address other than this machine."""
    if not net_guard.is_loopback(host):
        raise ToolError("a loopback --host (127.0.0.1, ::1 or localhost)", f"'{host}'", "this platform never listens on the network")


def require_share_host(host: str) -> None:
    """A shared bind address must be an IP literal (0.0.0.0, ::, or this machine's own address); host names are never resolved."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        raise ToolError("an IP address for --host with --share (e.g. 0.0.0.0)", f"'{host}'", "this tool never resolves host names") from None


def build_platform(watch_dir: Path, store_dir: Path, config: dict, background: bool = True,  # type: ignore[no-untyped-def]
                   share: bool = False, allow: list[str] | None = None, tls: bool = False):
    """Create the store, orchestrator and app. With `background` the watcher and worker threads start with the app.

    With `share` the app requires a login (at least one user must exist) and accepts other machines, optionally only from `allow`.
    """
    check_paths([watch_dir], store_dir)
    if not watch_dir.is_dir():
        raise ToolError("an existing input folder", "not a folder", "create the folder or fix --input")
    store = Store(store_dir)
    auth = None
    if share:
        if not store.users():
            store.close()
            raise ToolError("at least one user before sharing", "no users in the store", "run: python -m alert_analysis adduser --store <store> --user <name>")
        auth = Auth(store, parse_allow(allow), secure_cookie=tls)
    orchestrator = Orchestrator(store, watch_dir, store_dir, config)
    scanner = FolderScanner(watch_dir, store, config, float(config["watch"]["settle_seconds"]))
    stop, threads = threading.Event(), []

    def start() -> None:
        recovered = store.recover_interrupted()
        if recovered:
            log.warning("%d run(s) were interrupted by the last stop", recovered)
        if background:
            threads.extend([
                threading.Thread(target=watch, args=(scanner, orchestrator.plan, stop, float(config["watch"]["poll_seconds"])),
                                 name="watcher", daemon=True),
                threading.Thread(target=orchestrator.work, args=(stop,), name="worker", daemon=True)])
            for thread in threads:
                thread.start()

    def finish() -> None:
        stop.set()
        for thread in threads:
            thread.join(timeout=5)

    app = create_app(store, orchestrator, store_dir, start, finish, FRONTEND_DIST, auth)
    return app, store, orchestrator


def make_server(app, host: str, port: int, tls_cert: Path | None = None, tls_key: Path | None = None):  # type: ignore[no-untyped-def]
    """A uvicorn server that tells the open status streams to end as soon as Ctrl+C arrives, so stopping is quick."""
    import uvicorn

    class Server(uvicorn.Server):
        def handle_exit(self, sig, frame) -> None:  # type: ignore[no-untyped-def]
            app.state.stopping = True
            super().handle_exit(sig, frame)

    # The 2 second limit is a backstop for clients that ignore the end of the stream.
    return Server(uvicorn.Config(app, host=host, port=port, log_level="warning", access_log=False, timeout_graceful_shutdown=2,
                                 ssl_certfile=str(tls_cert) if tls_cert else None, ssl_keyfile=str(tls_key) if tls_key else None))


def serve(watch_dir: Path, store_dir: Path, config: dict, host: str, port: int, share: bool = False,
          allow: list[str] | None = None, tls_cert: Path | None = None, tls_key: Path | None = None) -> None:
    """Start the platform and block until it is stopped (Ctrl+C). Only listening and loopback sockets are allowed from here on."""
    if bool(tls_cert) != bool(tls_key):
        raise ToolError("both --tls-cert and --tls-key, or neither", "only one given", "give both files")
    if (tls_cert or allow) and not share:
        raise ToolError("--share together with --tls-cert or --allow", "those options without --share", "add --share")
    if share:
        require_share_host(host)
    else:
        require_loopback(host)
    app, store, _ = build_platform(watch_dir, store_dir, config, share=share, allow=allow, tls=bool(tls_cert))
    net_guard.install(allow_loopback=True)
    if share:
        scheme = "https" if tls_cert else "http"
        log.warning("SHARED MODE: other machines can reach %s://<this machine>:%d and must log in. Watching %s.", scheme, port, watch_dir)
        if not tls_cert:
            log.warning("No --tls-cert: passwords and reports travel unencrypted. Use only on a network you trust.")
        if not allow:
            log.warning("No --allow list: any machine that can reach this port can try to log in.")
    else:
        log.info("Serving on %s port %d (this machine only), watching %s. Open it in your browser at that address. Press Ctrl+C to stop.", host, port, watch_dir)
    try:
        make_server(app, host, port, tls_cert, tls_key).run()
    finally:
        store.close()
