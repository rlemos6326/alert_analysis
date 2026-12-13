"""CLI commands, path guard, offline run and sentinel leak tests (sections 19.5, 20.5)."""

import shutil
import socket
from pathlib import Path

import pandas as pd
import pytest

from alert_analysis import cli, panel
from alert_analysis.paths import project_root
from alert_analysis.synthetic import SENTINEL, write_dataset

COMMANDS = ["inspect", "run", "diagnose"]


@pytest.fixture
def inside_project():
    folder = project_root() / "tests" / "data" / "path_guard_check"
    folder.mkdir(parents=True, exist_ok=True)
    yield folder
    shutil.rmtree(folder)


@pytest.mark.parametrize("command", COMMANDS)
def test_refuses_input_inside_project(command: str, inside_project: Path, tmp_path: Path, capsys) -> None:
    assert cli.main([command, "--input", str(inside_project), "--out", str(tmp_path / "out")]) == 2
    assert "inside the project folder" in capsys.readouterr().err


@pytest.mark.parametrize("command", COMMANDS)
def test_refuses_out_inside_project(command: str, base_dir: Path, inside_project: Path, capsys) -> None:
    assert cli.main([command, "--input", str(base_dir), "--out", str(inside_project / "out")]) == 2
    assert "inside the project folder" in capsys.readouterr().err


@pytest.mark.parametrize("command", COMMANDS)
def test_refuses_out_inside_input(command: str, base_dir: Path, capsys) -> None:
    assert cli.main([command, "--input", str(base_dir), "--out", str(base_dir / "out")]) == 2
    assert "outside the --input folder" in capsys.readouterr().err


def test_accepts_synthetic_folder_inside_project(config_file, tmp_path: Path) -> None:
    folder = project_root() / "tests" / "data" / "synthetic_guard_check"
    try:
        write_dataset(folder)
        assert cli.main(["inspect", "--input", str(folder), "--out", str(tmp_path / "out"), "--config", str(config_file())]) == 0
    finally:
        shutil.rmtree(folder)


def test_selftest_with_guard(capsys) -> None:
    assert cli.main(["selftest"]) == 0
    assert "Selftest passed" in capsys.readouterr().err
    with pytest.raises(RuntimeError, match="disabled by design"):
        socket.create_connection(("127.0.0.1", 9))


def test_offline_run(base_dir: Path, config_file, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        pytest.fail("socket used during the run")

    monkeypatch.setattr(socket, "socket", fail)
    monkeypatch.setattr(socket, "create_connection", fail)
    monkeypatch.setattr(socket, "getaddrinfo", fail)
    out = tmp_path / "out"
    assert cli.main(["run", "--input", str(base_dir), "--out", str(out), "--config", str(config_file())]) == 0
    for name in ("panel.csv", "summary.md", "report.html", "results.xlsx", "config_used.yaml", "run_log.txt"):
        assert (out / name).stat().st_size > 0, name
    assert len(pd.read_csv(out / "panel.csv")) == 36 * 8


def test_tool_error_is_three_part_without_traceback(base_dir: Path, config_file, tmp_path: Path, capsys) -> None:
    config = config_file(header_row={"frequency": 2, "breakdown": None})
    assert cli.main(["run", "--input", str(base_dir), "--out", str(tmp_path / "out"), "--config", str(config)]) == 2
    err = capsys.readouterr().err
    assert "Expected:" in err and "Found:" in err and "Fix:" in err and "header_row" in err
    assert "Traceback" not in err


# Sentinel leak tests: SENTINEL may appear only in user-facing results, never in terminal, logs or diagnostics.

@pytest.fixture(params=["base", "header_messy"])
def sentinel_dir(request, tmp_path: Path) -> Path:
    return write_dataset(tmp_path / "data", request.param, sentinel=True)


def _assert_no_sentinel(capsys, *files: Path) -> None:
    captured = capsys.readouterr()
    assert SENTINEL not in captured.out and SENTINEL not in captured.err
    for path in files:
        assert SENTINEL not in path.read_text(encoding="utf-8"), path.name


def test_sentinel_not_in_inspect_diagnose_or_run_log(sentinel_dir: Path, config_file, tmp_path: Path, capsys) -> None:
    cfg, out = str(config_file()), tmp_path / "out"
    assert cli.main(["inspect", "--input", str(sentinel_dir), "--out", str(out), "--config", cfg]) == 0
    assert cli.main(["diagnose", "--input", str(sentinel_dir), "--out", str(out), "--config", cfg]) == 0
    assert cli.main(["run", "--input", str(sentinel_dir), "--out", str(out / "run"), "--config", cfg]) == 0
    _assert_no_sentinel(capsys, out / "inspect.txt", out / "diagnostics.txt", out / "run" / "run_log.txt")
    assert SENTINEL in (out / "run" / "panel.csv").read_text(encoding="utf-8")


def test_sentinel_not_in_failing_load(sentinel_dir: Path, config_file, tmp_path: Path, capsys) -> None:
    cfg, out = str(config_file(header_row={"frequency": 2, "breakdown": 2})), tmp_path / "out"
    assert cli.main(["run", "--input", str(sentinel_dir), "--out", str(out / "run"), "--config", cfg]) == 2
    assert cli.main(["diagnose", "--input", str(sentinel_dir), "--out", str(out), "--config", cfg]) == 0
    assert cli.main(["inspect", "--input", str(sentinel_dir), "--out", str(out), "--config", cfg]) == 0
    _assert_no_sentinel(capsys, out / "run" / "run_log.txt", out / "diagnostics.txt", out / "inspect.txt")
    assert "FAILED" in (out / "diagnostics.txt").read_text(encoding="utf-8")


def test_sentinel_in_library_exception(sentinel_dir: Path, config_file, tmp_path: Path, capsys,
                                       monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        pd.DataFrame()[f"{SENTINEL} missing column"]

    monkeypatch.setattr(panel, "derive_columns", broken)
    cfg, out = str(config_file()), tmp_path / "out"
    assert cli.main(["run", "--input", str(sentinel_dir), "--out", str(out / "run"), "--config", cfg]) == 2
    assert cli.main(["diagnose", "--input", str(sentinel_dir), "--out", str(out), "--config", cfg]) == 0
    captured_err = capsys.readouterr().err
    assert "KeyError" in captured_err and "details withheld" in captured_err and SENTINEL not in captured_err
    for path in (out / "run" / "run_log.txt", out / "diagnostics.txt"):
        assert SENTINEL not in path.read_text(encoding="utf-8")
    assert "KeyError" in (out / "diagnostics.txt").read_text(encoding="utf-8")


def test_verbose_local_prints_details_to_terminal_only(sentinel_dir: Path, config_file, tmp_path: Path, capsys,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise KeyError(f"{SENTINEL} missing column")

    monkeypatch.setattr(panel, "derive_columns", broken)
    out = tmp_path / "out"
    args = ["--verbose-local", "run", "--input", str(sentinel_dir), "--out", str(out), "--config", str(config_file())]
    assert cli.main(args) == 2
    assert SENTINEL in capsys.readouterr().err
    assert SENTINEL not in (out / "run_log.txt").read_text(encoding="utf-8")
