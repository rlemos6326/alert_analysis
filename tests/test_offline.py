"""Offline guarantees from section 20.5: source scan and socket guard."""

import ast
import socket
from pathlib import Path

import pytest

from alert_analysis import net_guard

SRC = Path(__file__).resolve().parents[1] / "src"
FORBIDDEN_MODULES = {
    "requests", "urllib.request", "urllib3", "http.client", "httpx", "aiohttp",
    "websockets", "ftplib", "smtplib", "telnetlib", "xmlrpc", "paramiko", "boto3",
    "botocore", "webbrowser", "subprocess", "pip", "google.cloud", "azure",
}
FORBIDDEN_CALLS = {("os", "system"), ("os", "popen")}


def _source_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _imported(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [a.name for a in node.names]
    if isinstance(node, ast.ImportFrom) and node.module:
        return [node.module] + [f"{node.module}.{a.name}" for a in node.names]
    return []


def _is_forbidden(module: str) -> bool:
    return any(module == m or module.startswith(m + ".") for m in FORBIDDEN_MODULES)


@pytest.mark.parametrize("path", _source_files(), ids=lambda p: p.name)
def test_source_has_no_network_code(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        for module in _imported(node):
            assert not _is_forbidden(module), f"{path.name}: forbidden import {module}"
            if module.split(".")[0] == "socket":
                assert path.name == "net_guard.py", f"{path.name}: socket import"
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            assert (node.value.id, node.attr) not in FORBIDDEN_CALLS, f"{path.name}: {node.value.id}.{node.attr}"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert "http://" not in node.value and "https://" not in node.value, f"{path.name}: URL string"


@pytest.fixture
def guarded(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, getattr(socket.socket, name))
    monkeypatch.setattr(socket, "create_connection", socket.create_connection)
    monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)
    net_guard.install()


def test_guard_blocks_connect(guarded: None) -> None:
    with socket.socket() as s:
        with pytest.raises(RuntimeError, match="disabled by design"):
            s.connect(("127.0.0.1", 9))
        with pytest.raises(RuntimeError):
            s.connect_ex(("127.0.0.1", 9))


def test_guard_blocks_resolve_and_create(guarded: None) -> None:
    with pytest.raises(RuntimeError):
        socket.getaddrinfo("example.invalid", 80)
    with pytest.raises(RuntimeError):
        socket.create_connection(("127.0.0.1", 9))


@pytest.fixture
def loopback_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, getattr(socket.socket, name))
    monkeypatch.setattr(socket, "create_connection", socket.create_connection)
    monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)
    net_guard.install(allow_loopback=True)


def test_loopback_mode_allows_this_machine_only(loopback_guard: None) -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(8)
        port = server.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port)):
            pass
        with socket.create_connection(("localhost", port)):
            pass
        with socket.socket() as client:
            assert client.connect_ex(("127.0.0.1", port)) == 0
    assert socket.getaddrinfo("localhost", 80)


@pytest.mark.parametrize("host", ["8.8.8.8", "example.invalid", "192.168.1.10", "0.0.0.0", ""])
def test_loopback_mode_still_blocks_everything_else(loopback_guard: None, host: str) -> None:
    with socket.socket() as s:
        with pytest.raises(RuntimeError, match="disabled by design"):
            s.connect((host, 80))
        with pytest.raises(RuntimeError):
            s.connect_ex((host, 80))
    with pytest.raises(RuntimeError):
        socket.create_connection((host, 80))
    with pytest.raises(RuntimeError):
        socket.getaddrinfo(host, 80)


def test_loopback_mode_blocks_binding_to_all_interfaces(loopback_guard: None) -> None:
    with pytest.raises(RuntimeError):
        socket.getaddrinfo(None, 80)


def test_default_install_still_blocks_loopback(guarded: None) -> None:
    with pytest.raises(RuntimeError):
        socket.create_connection(("localhost", 9))
    assert net_guard.is_loopback("::1") and not net_guard.is_loopback("10.0.0.1")
