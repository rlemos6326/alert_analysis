"""Two-period comparison dashboard: selection, math, outputs, privacy and determinism."""

import re
from pathlib import Path

import numpy as np
import pytest
from conftest import synthetic_config
from openpyxl import load_workbook

from alert_analysis.cli import main
from alert_analysis.compare import build_comparison, select_files
from alert_analysis.dashboard import write_dashboard
from alert_analysis.errors import ToolError
from alert_analysis.metrics import weighted_mean
from alert_analysis.synthetic import write_dataset


@pytest.fixture(scope="module")
def built(base_dir: Path, tmp_path_factory: pytest.TempPathFactory):
    out = tmp_path_factory.mktemp("compare") / "out"
    comp = build_comparison([base_dir], out, synthetic_config(), "Q1_2026", "Q2_2026")
    return comp, write_dashboard(comp, out), out


def test_selects_two_files_in_date_order(base_dir: Path) -> None:
    files = select_files([base_dir], synthetic_config(), "q2_2026", "Q1_2026")
    assert [f.name.split("_report_")[1] for f in files] == ["Q1_2026.xlsx", "Q2_2026.xlsx"]


@pytest.mark.parametrize("a,b", [("Q1_2026", "Q1_2026"), ("Q1_2026", "Q9_2026")])
def test_bad_selection_is_refused(base_dir: Path, a: str, b: str) -> None:
    with pytest.raises(ToolError):
        select_files([base_dir], synthetic_config(), a, b)


def test_overlapping_periods_are_refused(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "overlap", overlap=True)
    with pytest.raises(ToolError, match="share dates"):
        select_files([folder], synthetic_config(), "March_2026", "Q1_2026")


def test_kpis_match_hand_computed_values(built) -> None:
    comp, _, _ = built
    panel = comp.ctx.panel
    for label, column in ((comp.before, "before"), (comp.after, "after")):
        rows = panel[(panel["period_label"] == label) & (panel["frequency_count"] > 0)]
        k = comp.tables["kpis"].set_index("kpi")[column]
        expect = weighted_mean(rows["mean_mtta_minutes"], rows["frequency_count"])
        assert k["weighted_mtta_minutes"] == pytest.approx(expect)
        assert k["alerts_per_30d"] == pytest.approx(rows["frequency_count"].sum() * 30 / rows["days"].iloc[0])
    kp = comp.tables["kpis"]
    assert np.allclose(kp["change"], kp["after"] - kp["before"])


def test_rate_plus_mix_equals_change(built) -> None:
    times = built[0].tables["time_decomposition"]
    assert np.allclose(times["rate"] + times["mix"], times["change"], atol=1e-9)
    parts = built[0].tables["count_decomposition"].set_index("component")["alerts_per_30d"]
    assert parts.drop(["start", "end"]).sum() == pytest.approx(parts["end"] - parts["start"])


def test_outputs_exist_and_are_clean(built) -> None:
    _, files, out = built
    assert [f.name for f in files] == ["dashboard.html", "dashboard.pdf", "dashboard.xlsx"]
    for f in files:
        assert f.stat().st_size > 0
    assert files[1].read_bytes().startswith(b"%PDF")
    page = files[0].read_text(encoding="utf-8")
    assert not re.search(r"\bnan\b", page, re.IGNORECASE)
    assert not re.search(r"https?://|<script|<link|@import|src=\"(?!data:)", page)
    sheets = load_workbook(files[2]).sheetnames
    assert sheets[0] == "01_kpis" and sheets[-1] == "data_quality"
    assert len(list((out / "charts").glob("*.png"))) >= 3


def test_cli_compare_and_determinism(base_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("alert_analysis.cli.load_config", lambda path=None: synthetic_config())
    runs = []
    for name in ("one", "two"):
        out = tmp_path / name
        assert main(["compare", "--input", str(base_dir), "--a", "Q1_2026", "--b", "Q2_2026", "--out", str(out)]) == 0
        runs.append(out)
    assert (runs[0] / "dashboard.html").read_bytes() == (runs[1] / "dashboard.html").read_bytes()
    assert (runs[0] / "dashboard.pdf").read_bytes() == (runs[1] / "dashboard.pdf").read_bytes()
    logged = (runs[0] / "run_log.txt").read_text(encoding="utf-8")
    assert "Wrote" in logged


def test_cli_refuses_unknown_period(base_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("alert_analysis.cli.load_config", lambda path=None: synthetic_config())
    assert main(["compare", "--input", str(base_dir), "--a", "Q1_2026", "--b", "Q9_2026", "--out", str(tmp_path / "x")]) == 2
