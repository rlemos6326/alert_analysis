"""Local API (section 21): endpoints, guards against non-local requests, report path safety, the serve command's host rule."""

import json
from pathlib import Path

import pytest
from conftest import synthetic_config
from fastapi.testclient import TestClient

from alert_analysis.errors import ToolError
from alert_analysis.serve import build_platform, require_loopback
from alert_analysis.synthetic import PERIODS, write_period
from alert_analysis.watcher import FolderScanner

CONFIG = synthetic_config()
BASE = "http://127.0.0.1"


@pytest.fixture(scope="module")
def platform(tmp_path_factory: pytest.TempPathFactory):
    base = tmp_path_factory.mktemp("api")
    watch, root = base / "in", base / "store"
    watch.mkdir()
    for period in [p for p in PERIODS if p.label in ("Q1_2026", "Q2_2026")]:
        write_period(watch, period)
    app, store, orchestrator = build_platform(watch, root, CONFIG, background=False)
    scanner = FolderScanner(watch, store, CONFIG, settle_seconds=0)
    scanner.scan(0)
    orchestrator.plan(scanner.scan(1))
    while orchestrator.work_once():
        pass
    with TestClient(app, base_url=BASE) as client:
        yield {"client": client, "store": store, "root": root, "orch": orchestrator}
    store.close()


def test_health_status_and_files(platform) -> None:
    c = platform["client"]
    assert c.get("/api/health").json() == {"ok": True}
    status = c.get("/api/status").json()
    assert status["files_present"] == 2 and status["run_counts"].get("succeeded") == 4
    assert [f["period_label"] for f in c.get("/api/files").json()] == ["Q1_2026", "Q2_2026"]
    assert c.get("/api/files/events").json()


def test_periods_and_runs(platform) -> None:
    c = platform["client"]
    assert c.get("/api/periods").json()["labels"] == ["Q1_2026", "Q2_2026"]
    runs = c.get("/api/runs").json()
    assert {r["kind"] for r in runs} == {"inspect", "run", "compare", "patterns"}
    assert [r["kind"] for r in c.get("/api/runs", params={"kind": "compare"}).json()] == ["compare"]
    assert c.get("/api/runs", params={"kind": "rm"}).status_code == 422
    run_id = next(r["id"] for r in runs if r["kind"] == "compare")
    assert c.get(f"/api/runs/{run_id}").json()["status"] == "succeeded"
    assert c.get("/api/runs/9999").status_code == 404
    files = c.get(f"/api/runs/{run_id}/files").json()
    assert any(f["path"].endswith("dashboard.html") for f in files)


def test_every_finished_run_exposes_a_page_or_charts_the_dashboard_can_show(platform) -> None:
    c = platform["client"]
    by_kind = {r["kind"]: r for r in c.get("/api/runs").json()}
    paths = {k: [f["path"] for f in c.get(f"/api/runs/{r['id']}/files").json()] for k, r in by_kind.items()}
    assert any(p.endswith("/dashboard.html") for p in paths["compare"])
    assert any(p.endswith("/report.html") for p in paths["run"])
    assert any(p.endswith(".png") for p in paths["patterns"]) and any(p.endswith("/patterns.md") for p in paths["patterns"])
    assert any(p.endswith("/dashboard.html") for p in paths["patterns"])
    for page in [p for p in paths["compare"] + paths["run"] + paths["patterns"] if p.endswith(".html")]:
        html = c.get(f"/reports/{page}").text
        assert "<script" not in html and "http://" not in html and "https://" not in html  # renders under the CSP


def test_manual_run_validation(platform) -> None:
    c = platform["client"]
    assert c.post("/api/runs", json={"kind": "compare", "labels": ["Q1_2026"]}).status_code == 422
    assert c.post("/api/runs", json={"kind": "patterns", "labels": ["Q9_2030"]}).status_code == 422
    first = c.post("/api/runs", json={"kind": "patterns", "labels": ["Q1_2026"]})
    assert first.status_code == 202
    assert c.post("/api/runs", json={"kind": "patterns", "labels": ["Q1_2026"]}).status_code == 409
    assert platform["orch"].work_once()
    assert c.get(f"/api/runs/{first.json()['id']}").json()["status"] == "succeeded"


def test_alert_search_sort_and_series(platform) -> None:
    c = platform["client"]
    everything = c.get("/api/alerts", params={"limit": 500}).json()
    assert everything["total"] > 5 and len(everything["items"]) == everything["total"]
    burdens = [r["burden_mttr_min"] for r in everything["items"]]
    assert burdens == sorted(burdens, reverse=True)
    top = everything["items"][0]
    hit = c.get("/api/alerts", params={"q": top["alert_key"][:6]}).json()
    assert top["alert_key"] in {r["alert_key"] for r in hit["items"]}
    assert c.get("/api/alerts", params={"q": "zzz-not-there"}).json() == {"total": 0, "items": []}
    assert c.get("/api/alerts", params={"q": "%"}).json()["total"] == 0  # LIKE wildcards are escaped
    assert c.get("/api/alerts", params={"sort": "drop table"}).status_code == 422
    by_name = c.get("/api/alerts", params={"sort": "alert_key", "descending": False, "limit": 500}).json()["items"]
    assert [r["alert_key"] for r in by_name] == sorted(r["alert_key"] for r in by_name)
    series = c.get(f"/api/alerts/{top['alert_key']}").json()
    assert [r["period_label"] for r in series["series"]] == ["Q1_2026", "Q2_2026"]
    assert c.get("/api/alerts/does-not-exist").status_code == 404
    assert c.get("/api/alerts", params={"limit": 2, "offset": 1}).json()["items"][0]["alert_key"] == everything["items"][1]["alert_key"]


def test_reports_are_served_only_from_inside_the_reports_folder(platform) -> None:
    c = platform["client"]
    run = next(r for r in c.get("/api/runs").json() if r["kind"] == "compare")
    page = c.get(f"/reports/{run['out_dir']}/dashboard.html")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    for bad in ("../alert_store.sqlite", "%2e%2e/alert_store.sqlite", "..%2Falert_store.sqlite", "/etc/hosts",
                "%2Fetc%2Fhosts", f"{run['out_dir']}/../../alert_store.sqlite", "missing.html", "", "%00"):
        assert c.get(f"/reports/{bad}").status_code in (404, 405, 422), bad
    assert (platform["root"] / "alert_store.sqlite").is_file()


def test_report_symlink_escaping_the_folder_is_refused(platform, tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("SENTINEL", encoding="utf-8")
    link = platform["root"] / "reports" / "leak.txt"
    link.symlink_to(secret)
    try:
        assert platform["client"].get("/reports/leak.txt").status_code == 404
    finally:
        link.unlink()


def test_non_local_host_or_origin_is_refused(platform) -> None:
    c = platform["client"]
    assert c.get("/api/health", headers={"host": "evil.example"}).status_code == 403
    assert c.get("/api/health", headers={"host": "127.0.0.1.evil.example"}).status_code == 403
    assert c.get("/api/health", headers={"origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/runs", json={"kind": "inspect"}, headers={"origin": "https://evil.example"}).status_code == 403
    assert c.get("/api/health", headers={"origin": "http://localhost:5173"}).status_code == 200
    assert c.get("/api/health", headers={"host": "[::1]:8765"}).status_code == 200


def test_responses_forbid_loading_anything_remote_and_enable_no_cors(platform) -> None:
    response = platform["client"].get("/api/health", headers={"origin": "http://localhost:5173"})
    assert "access-control-allow-origin" not in response.headers
    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "http" not in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    assert platform["client"].get("/docs").status_code == 404 and platform["client"].get("/openapi.json").status_code == 404


def test_status_stream_sends_a_snapshot(platform) -> None:
    with platform["client"].stream("GET", "/api/status/stream", params={"limit": 1, "interval": 0.05}) as response:
        first = next(line for line in response.iter_lines() if line.startswith("data: "))
    assert json.loads(first[6:])["files_present"] == 2


def test_serve_refuses_non_loopback_hosts() -> None:
    for host in ("0.0.0.0", "192.168.1.5", "example.com", ""):
        with pytest.raises(ToolError):
            require_loopback(host)
    for host in ("127.0.0.1", "localhost", "::1"):
        require_loopback(host)


def test_serve_refuses_paths_inside_the_project_and_input(tmp_path: Path) -> None:
    watch = tmp_path / "in"
    watch.mkdir()
    with pytest.raises(ToolError):
        build_platform(watch, watch / "store", CONFIG)
    with pytest.raises(ToolError):
        build_platform(tmp_path / "missing", tmp_path / "store", CONFIG)
    with pytest.raises(ToolError):
        build_platform(watch, Path(__file__).resolve().parents[1] / "platform_store", CONFIG)


def test_start_marks_runs_left_running_as_interrupted(tmp_path: Path) -> None:
    watch = tmp_path / "in"
    watch.mkdir()
    app, store, _ = build_platform(watch, tmp_path / "store", CONFIG, background=False)
    run_id = store.enqueue_run("inspect", {}, "t")
    store.start_run(run_id)
    with TestClient(app, base_url=BASE):
        pass
    assert store.run(run_id)["status"] == "interrupted"
    store.close()
