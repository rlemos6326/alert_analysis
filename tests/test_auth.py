"""Shared mode (section 21.6): password hashing, login, sessions, lockout, allow-list, origin rules, serve's safety checks."""

from pathlib import Path

import pytest
from conftest import synthetic_config
from fastapi.testclient import TestClient

from alert_analysis.auth import MAX_FAILURES, Auth, check_new_credentials, hash_password, parse_allow, verify_password
from alert_analysis.errors import ToolError
from alert_analysis.serve import build_platform, require_share_host
from alert_analysis.store import Store
from alert_analysis.synthetic import PERIODS, write_period

CONFIG = synthetic_config()
PASSWORD = "correct horse battery"
HOST = "http://analysis.internal:8765"


def test_password_hashes_are_salted_and_verified() -> None:
    first, second = hash_password(PASSWORD), hash_password(PASSWORD)
    assert first != second and PASSWORD not in first
    assert verify_password(PASSWORD, first) and not verify_password("wrong password!", first)
    assert not verify_password(PASSWORD, None) and not verify_password(PASSWORD, "garbage")


def test_credential_rules_and_allow_list() -> None:
    check_new_credentials("asha.k", PASSWORD)
    for user, password in (("A", PASSWORD), ("asha k", PASSWORD), ("asha.k", "short")):
        with pytest.raises(ToolError):
            check_new_credentials(user, password)
    with pytest.raises(ToolError):
        parse_allow(["not-an-ip"])
    assert len(parse_allow(["10.20.30.0/24", "10.1.1.7"])) == 2


def test_sessions_expire_lock_and_end_with_the_user(tmp_path: Path) -> None:
    store = Store(tmp_path / "s")
    store.set_user("asha.k", hash_password(PASSWORD))
    auth = Auth(store, parse_allow(["10.20.30.0/24"]))
    assert auth.ip_allowed("10.20.30.9") and auth.ip_allowed("127.0.0.1") and not auth.ip_allowed("10.20.31.9")
    assert not auth.ip_allowed("garbage") and not auth.ip_allowed(None)
    token = auth.login("Asha.K", PASSWORD, "10.20.30.9", now=0)
    assert auth.user_for(token, now=1) == "asha.k"
    assert auth.user_for(token, now=13 * 3600) is None
    token = auth.login("asha.k", PASSWORD, "10.20.30.9", now=0)
    store.remove_user("asha.k")
    assert auth.user_for(token, now=1) is None
    store.set_user("asha.k", hash_password(PASSWORD))
    for _ in range(MAX_FAILURES):
        assert auth.login("asha.k", "wrong password!", "10.20.30.10", now=5) is None
    with pytest.raises(PermissionError):
        auth.login("asha.k", PASSWORD, "10.20.30.10", now=6)
    assert auth.login("asha.k", PASSWORD, "10.20.30.10", now=1000) is not None


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory):
    base = tmp_path_factory.mktemp("shared")
    watch, root = base / "in", base / "store"
    watch.mkdir()
    for period in [p for p in PERIODS if p.label in ("Q1_2026", "Q2_2026")]:
        write_period(watch, period)
    Store(root).set_user("asha.k", hash_password(PASSWORD))
    app, store, _ = build_platform(watch, root, CONFIG, background=False, share=True, allow=["10.20.30.0/24"])
    client = TestClient(app, base_url=HOST, client=("10.20.30.9", 50000))
    outsider = TestClient(app, base_url=HOST, client=("192.168.9.9", 50000))
    with client, outsider:
        yield {"client": client, "outsider": outsider, "app": app, "root": root}
    store.close()


def _login(client: TestClient, password: str = PASSWORD):
    return client.post("/api/login", json={"user": "asha.k", "password": password}, headers={"Origin": HOST})


def test_data_needs_a_login_but_the_page_and_me_do_not(shared) -> None:
    client = TestClient(shared["app"], base_url=HOST, client=("10.20.30.9", 1))
    assert client.get("/api/me").json() == {"auth_required": True, "user": None}
    for path in ("/api/files", "/api/runs", "/api/alerts", "/api/status", "/api/status/stream", "/reports/x/y.html"):
        assert client.get(path).status_code == 401, path
    assert client.get("/api/health").status_code == 200


def test_login_gives_full_access_and_logout_ends_it(shared) -> None:
    client = TestClient(shared["app"], base_url=HOST, client=("10.20.30.9", 2))
    assert _login(client, "wrong password!").status_code == 401
    ok = _login(client)
    assert ok.status_code == 200 and "httponly" in ok.headers["set-cookie"].lower() and "samesite=strict" in ok.headers["set-cookie"].lower()
    assert client.get("/api/me").json()["user"] == "asha.k"
    assert client.get("/api/files").status_code == 200
    created = client.post("/api/runs", json={"kind": "inspect"}, headers={"Origin": HOST})
    assert created.status_code == 202
    client.post("/api/logout", headers={"Origin": HOST})
    assert client.get("/api/files").status_code == 401


def test_writes_need_a_matching_origin(shared) -> None:
    client = TestClient(shared["app"], base_url=HOST, client=("10.20.30.9", 3))
    _login(client)
    assert client.post("/api/runs", json={"kind": "inspect"}).status_code == 403
    assert client.post("/api/runs", json={"kind": "inspect"}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.get("/api/files", headers={"Origin": "http://evil.example"}).status_code == 403


def test_addresses_outside_the_allow_list_are_refused(shared) -> None:
    assert shared["outsider"].get("/api/me").status_code == 403
    assert _login(shared["outsider"]).status_code == 403


def test_repeated_failures_are_blocked(shared) -> None:
    client = TestClient(shared["app"], base_url=HOST, client=("10.20.30.77", 4))
    codes = [_login(client, "wrong password!").status_code for _ in range(MAX_FAILURES + 1)]
    assert codes[:MAX_FAILURES] == [401] * MAX_FAILURES and codes[-1] == 429


def test_sharing_needs_a_user_and_an_ip_host(tmp_path: Path) -> None:
    watch = tmp_path / "in"
    watch.mkdir()
    with pytest.raises(ToolError):
        build_platform(watch, tmp_path / "store", CONFIG, background=False, share=True)
    for host in ("0.0.0.0", "::", "10.20.30.5"):
        require_share_host(host)
    for host in ("example.com", "", "localhost.localdomain"):
        with pytest.raises(ToolError):
            require_share_host(host)


def test_loopback_mode_is_unchanged_and_has_no_login(tmp_path: Path) -> None:
    watch = tmp_path / "in"
    watch.mkdir()
    app, store, _ = build_platform(watch, tmp_path / "store", CONFIG, background=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/me").json() == {"auth_required": False, "user": None}
        assert client.get("/api/files").status_code == 200
    with TestClient(app, base_url="http://analysis.internal") as client:
        assert client.get("/api/files").status_code == 403
    store.close()
