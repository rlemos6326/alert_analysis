"""Ctrl+C must stop `serve` quickly even while a browser holds the live status stream open."""

import signal
import socket
import threading
import time
from pathlib import Path

from conftest import synthetic_config

from alert_analysis.serve import build_platform, make_server


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_stop_is_quick_with_an_open_status_stream(tmp_path: Path) -> None:
    (tmp_path / "in").mkdir()
    app, store, _ = build_platform(tmp_path / "in", tmp_path / "store", synthetic_config(), background=True)
    port = _free_port()
    server = make_server(app, "127.0.0.1", port)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started
    client = socket.create_connection(("127.0.0.1", port))
    client.sendall(b"GET /api/status/stream HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
    time.sleep(0.5)
    began = time.time()
    server.handle_exit(signal.SIGINT, None)  # what Ctrl+C does
    thread.join(timeout=10)
    client.close()
    assert not thread.is_alive() and time.time() - began < 4
    store.close()
