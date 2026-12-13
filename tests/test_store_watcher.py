"""SQLite store and folder scanner (section 21): idempotent file tracking and the run queue."""

import os
import threading
from pathlib import Path

import pytest
from conftest import synthetic_config

from alert_analysis.store import Store
from alert_analysis.watcher import FolderScanner, hash_file, watch

PREFIX = synthetic_config()["file_prefix"]
SETTLE = 10


@pytest.fixture
def store(tmp_path: Path):
    s = Store(tmp_path / "store")
    yield s
    s.close()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    path = tmp_path / "in"
    path.mkdir()
    return path


def _write(folder: Path, name: str, content: bytes, mtime: int) -> Path:
    path = folder / name
    path.write_bytes(content)
    os.utime(path, ns=(mtime * 10**9, mtime * 10**9))
    return path


def _scanner(folder: Path, store: Store) -> FolderScanner:
    return FolderScanner(folder, store, synthetic_config(), SETTLE)


def test_new_file_is_reported_only_after_it_settles(folder: Path, store: Store) -> None:
    _write(folder, f"{PREFIX}_Q1_2026.xlsx", b"one", 1000)
    scanner = _scanner(folder, store)
    assert scanner.scan(0) == []        # first sighting
    assert scanner.scan(5) == []        # stable, but not for long enough
    events = scanner.scan(11)
    assert [(e.name, e.event, e.period_label) for e in events] == [(f"{PREFIX}_Q1_2026.xlsx", "new", "Q1_2026")]
    assert scanner.scan(30) == []       # the same file is not reported twice
    row = store.files()[0]
    assert row["sha256"] == hash_file(folder / f"{PREFIX}_Q1_2026.xlsx") and row["granularity"] == "quarter"


def test_a_file_still_being_copied_is_not_hashed(folder: Path, store: Store) -> None:
    path = _write(folder, f"{PREFIX}_July_2026.xlsx", b"a", 1000)
    scanner = _scanner(folder, store)
    scanner.scan(0)
    _write(folder, path.name, b"ab", 1005)  # grew between scans
    assert scanner.scan(11) == []           # signature changed, the settle clock restarts
    assert store.files() == []
    assert [e.event for e in scanner.scan(22)] == ["new"]


def test_changed_missing_and_returned(folder: Path, store: Store) -> None:
    name = f"{PREFIX}_Q2_2026.xlsx"
    _write(folder, name, b"v1", 1000)
    scanner = _scanner(folder, store)
    scanner.scan(0)
    scanner.scan(11)
    _write(folder, name, b"v2-longer", 2000)
    scanner.scan(20)
    assert [e.event for e in scanner.scan(31)] == ["changed"]
    (folder / name).unlink()
    assert [e.event for e in scanner.scan(40)] == ["missing"]
    assert store.files()[0]["status"] == "missing" and scanner.scan(50) == []
    _write(folder, name, b"v2-longer", 3000)  # same bytes as before the delete
    scanner.scan(60)
    assert [e.event for e in scanner.scan(71)] == ["returned"]
    assert [e["event"] for e in store.file_events()] == ["returned", "missing", "changed", "new"]


def test_restart_does_not_rerun_known_files(folder: Path, store: Store) -> None:
    _write(folder, f"{PREFIX}_Q1_2026.xlsx", b"one", 1000)
    first = _scanner(folder, store)
    first.scan(0)
    assert len(first.scan(11)) == 1
    second = _scanner(folder, store)  # fresh process, same store
    second.scan(0)
    assert second.scan(11) == []


def test_only_workbooks_and_side_files_are_tracked(folder: Path, store: Store) -> None:
    for name in (f"~${PREFIX}_Q1_2026.xlsx", ".hidden.xlsx", "notes.txt", "other_report_Q1_2026.xlsx"):
        _write(folder, name, b"x", 1000)
    _write(folder, f"{PREFIX}_Whenever_2026.xlsx", b"x", 1000)
    _write(folder, "aliases.csv", b"a,b", 1000)
    (folder / "sub").mkdir()
    scanner = _scanner(folder, store)
    scanner.scan(0)
    events = scanner.scan(11)
    assert [e.name for e in events] == ["aliases.csv"]
    assert scanner.unrecognised == [f"{PREFIX}_Whenever_2026.xlsx"]


def test_queue_is_fifo_deduplicated_and_recoverable(store: Store) -> None:
    first = store.enqueue_run("inspect", {}, "file-change")
    assert store.enqueue_run("inspect", {}, "file-change") is None  # identical run already waiting
    second = store.enqueue_run("compare", {"labels": ["Q1_2026", "Q2_2026"]}, "file-change")
    assert store.next_queued()["id"] == first
    store.start_run(first)
    assert store.next_queued()["id"] == second
    store.finish_run(first, True, "inspect-1", 3, "ok")
    assert store.run(first)["status"] == "succeeded" and store.run(first)["warning_count"] == 3
    store.start_run(second)
    assert store.recover_interrupted() == 1 and store.run(second)["status"] == "interrupted"
    assert store.enqueue_run("inspect", {}, "manual") is not None  # allowed again once the first left the queue
    assert [r["kind"] for r in store.runs()] == ["inspect", "compare", "inspect"]
    assert store.run(second)["args"] == {"labels": ["Q1_2026", "Q2_2026"]}


def test_unknown_run_kind_is_refused(store: Store) -> None:
    with pytest.raises(ValueError):
        store.enqueue_run("rm -rf", {}, "manual")


def test_watch_loop_passes_events_and_stops(folder: Path, store: Store) -> None:
    _write(folder, f"{PREFIX}_Q1_2026.xlsx", b"one", 1000)
    scanner = FolderScanner(folder, store, synthetic_config(), 0)
    stop, seen = threading.Event(), []

    def on_events(events) -> None:
        seen.extend(events)
        stop.set()

    watch(scanner, on_events, stop, poll_seconds=0.01)
    assert [e.event for e in seen] == ["new"]


def test_watch_loop_survives_a_failed_pass(folder: Path, store: Store, caplog: pytest.LogCaptureFixture) -> None:
    class Broken:
        calls = 0

        def scan(self):
            Broken.calls += 1
            if Broken.calls == 1:
                raise KeyError("SENTINEL_ALERT_TEXT")
            stop.set()
            return []

    stop = threading.Event()
    watch(Broken(), lambda events: None, stop, poll_seconds=0.01)
    assert Broken.calls == 2 and "SENTINEL_ALERT_TEXT" not in caplog.text and "KeyError" in caplog.text
