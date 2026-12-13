"""Orchestrator (section 21): analysis set, workspace, queued runs executed in-process, failures and idempotence."""

import hashlib
import logging
from datetime import date
from pathlib import Path

import pytest
from conftest import synthetic_config

from alert_analysis.errors import ToolError
from alert_analysis.orchestrator import Orchestrator, build_analysis_set
from alert_analysis.store import Store
from alert_analysis.synthetic import PERIODS, PREFIX, Period, write_period
from alert_analysis.watcher import FolderScanner

CONFIG = synthetic_config()
AUGUST = Period("August_2026", date(2026, 8, 1), date(2026, 8, 31), 6)


def _rows(*names: str) -> list[dict]:
    return [{"name": f"{PREFIX}_{n}.xlsx"} for n in names]


def test_complete_month_triple_becomes_one_quarter() -> None:
    aset = build_analysis_set(_rows("Q1_2026", "Q2_2026", "July_2026", "August_2026", "September_2026"), CONFIG)
    assert aset.labels == ["Q1_2026", "Q2_2026", "Q3_2026"]
    assert [q.label for q, _ in aset.combined] == ["Q3_2026"] and len(aset.combined[0][1]) == 3


def test_incomplete_quarter_stays_as_months() -> None:
    aset = build_analysis_set(_rows("Q2_2026", "July_2026", "September_2026"), CONFIG)
    assert aset.labels == ["Q2_2026", "July_2026", "September_2026"] and not aset.combined


def test_a_real_quarter_file_supersedes_its_months() -> None:
    aset = build_analysis_set(_rows("Q3_2026", "July_2026", "August_2026", "September_2026"), CONFIG)
    assert aset.labels == ["Q3_2026"] and len(aset.superseded) == 3
    aset = build_analysis_set([{"name": "aliases.csv"}, *_rows("Q3_2026")], CONFIG)
    assert aset.side_files == ["aliases.csv"]


def _digest(folder: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())}


@pytest.fixture(scope="module")
def platform(tmp_path_factory: pytest.TempPathFactory):
    base = tmp_path_factory.mktemp("platform")
    watch, root = base / "in", base / "store"
    watch.mkdir()
    for period in [p for p in PERIODS if p.label in ("Q1_2026", "Q2_2026", "July_2026", "September_2026")] + [AUGUST]:
        write_period(watch, period)
    store = Store(root)
    scanner = FolderScanner(watch, store, CONFIG, settle_seconds=0)
    orchestrator = Orchestrator(store, watch, root, CONFIG)
    scanner.scan(0)
    events = scanner.scan(1)
    handlers = list(logging.getLogger().handlers)
    before = _digest(watch)
    planned = orchestrator.plan(events)
    while orchestrator.work_once():
        pass
    yield {"store": store, "scanner": scanner, "orch": orchestrator, "watch": watch, "root": root, "events": events,
           "planned": planned, "before": before, "handlers": handlers}
    store.close()


def test_file_changes_queue_the_four_commands(platform) -> None:
    assert len(platform["events"]) == 5 and len(platform["planned"]) == 4
    runs = {r["kind"]: r for r in platform["store"].runs()}
    assert set(runs) == {"inspect", "run", "compare", "patterns"}
    assert runs["compare"]["args"] == {"labels": ["Q1_2026", "Q2_2026", "Q3_2026"]}
    assert runs["patterns"]["args"] == {"labels": ["Q3_2026"]}


def test_every_run_succeeds_and_writes_its_outputs(platform) -> None:
    runs = {r["kind"]: r for r in platform["store"].runs()}
    assert {r["status"] for r in runs.values()} == {"succeeded"}, {k: r["message"] for k, r in runs.items()}
    reports = platform["root"] / "reports"
    assert all((reports / r["out_dir"] / "run_log.txt").stat().st_size > 0 for r in runs.values())
    assert any(f.stat().st_size > 1000 for f in (reports / runs["compare"]["out_dir"]).rglob("*.html"))


def test_input_files_are_untouched_and_the_workspace_is_removed(platform) -> None:
    assert _digest(platform["watch"]) == platform["before"]
    assert not any((platform["root"] / "workspace").iterdir())


def test_logging_handlers_are_restored(platform) -> None:
    assert logging.getLogger().handlers == platform["handlers"]


def test_nothing_reruns_until_a_file_changes(platform) -> None:
    scanner, orch = platform["scanner"], platform["orch"]
    scanner.scan(10)
    events = scanner.scan(11)
    assert events == [] and orch.plan(events) == []


def test_manual_runs_are_validated(platform) -> None:
    orch = platform["orch"]
    with pytest.raises(ToolError):
        orch.enqueue_manual("compare", ["Q1_2026"])
    with pytest.raises(ToolError):
        orch.enqueue_manual("patterns", ["Q9_2030"])
    with pytest.raises(ToolError):
        orch.enqueue_manual("rm", [])
    run_id = orch.enqueue_manual("patterns", ["Q1_2026", "Q2_2026"])
    assert run_id and platform["store"].run(run_id)["args"] == {"labels": ["Q1_2026", "Q2_2026"]}
    assert orch.enqueue_manual("patterns", ["Q1_2026", "Q2_2026"]) is None
    assert orch.work_once() and platform["store"].run(run_id)["status"] == "succeeded"


def test_a_broken_workbook_fails_safely_and_leaks_nothing(tmp_path: Path) -> None:
    watch, root = tmp_path / "in", tmp_path / "store"
    watch.mkdir()
    (watch / f"{PREFIX}_Q1_2026.xlsx").write_bytes(b"SENTINEL_SECRET_TEXT is not a workbook")
    store = Store(root)
    scanner = FolderScanner(watch, store, CONFIG, 0)
    orch = Orchestrator(store, watch, root, CONFIG)
    scanner.scan(0)
    assert len(orch.plan(scanner.scan(1))) == 3
    while orch.work_once():
        pass
    runs = {r["kind"]: r for r in store.runs()}
    assert "failed" in {r["status"] for r in runs.values()}
    logs = "".join(p.read_text(encoding="utf-8") for p in (root / "reports").rglob("*") if p.is_file())
    assert "SENTINEL_SECRET_TEXT" not in logs + "".join(str(r["message"]) for r in runs.values())
    store.close()


def test_runs_skip_when_inspect_failed_in_the_same_batch(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    orch = Orchestrator(store, tmp_path, tmp_path / "store", CONFIG)
    inspect_id = store.enqueue_run("inspect", {}, "files:t")
    run_id = store.enqueue_run("run", {}, "files:t")
    store.start_run(inspect_id)
    store.finish_run(inspect_id, False, None, None, "failed")
    assert orch.work_once() and store.run(run_id)["status"] == "skipped"
    store.close()
