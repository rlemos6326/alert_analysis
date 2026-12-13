"""Three-period compare: tables, dashboard files and refusals."""

import re
from pathlib import Path

import pandas as pd
import pytest
from conftest import synthetic_config

from alert_analysis.cli import main
from alert_analysis.compare_multi import build_multi
from alert_analysis.dashboard_multi import write_multi_dashboard
from alert_analysis.errors import ToolError


@pytest.fixture(scope="module")
def built(base_dir: Path, tmp_path_factory: pytest.TempPathFactory):
    out = tmp_path_factory.mktemp("multi") / "out"
    comp = build_multi([base_dir], out, synthetic_config(), ["Q1_2026", "Q2_2025", "Q2_2026"])
    return comp, write_multi_dashboard(comp, out), out


def test_labels_are_in_date_order_with_two_steps(built) -> None:
    comp, _, _ = built
    assert comp.labels == ["Q2_2025", "Q1_2026", "Q2_2026"]
    assert set(comp.tables["step_wins"]["from_period"]) <= {"Q2_2025", "Q1_2026"}
    assert list(comp.tables["kpis"].columns[2:5]) == comp.labels


def test_kpis_match_the_scoreboard(built) -> None:
    comp, _, _ = built
    k = comp.tables["kpis"].set_index("kpi")
    totals = comp.tables["period_totals"].set_index("period")
    for label in comp.labels:
        assert k.loc["alerts_per_30d", label] == pytest.approx(totals.loc[label, "total_alerts"] * 30 / totals.loc[label, "days"])


def test_planted_rising_alert_is_found(built) -> None:
    comp, _, _ = built
    trends = comp.tables["persistent_trends"]
    assert (trends["direction"] == "rising every period").any()
    assert not trends["alert_description"].isna().any()


def test_dashboard_files_exist_and_have_no_nan(built) -> None:
    _, files, out = built
    html = files[0].read_text(encoding="utf-8")
    assert "MTTA coverage" in html
    assert "03_mtta_coverage" in pd.ExcelFile(files[2]).sheet_names
    for path in files:
        assert path.stat().st_size > 1000
    html = re.sub(r"base64,[A-Za-z0-9+/=]+", "", files[0].read_text(encoding="utf-8"))
    assert not re.search(r"\bnan\b", html.casefold()) and "http" not in html
    assert len(list((out / "charts").glob("*.png"))) >= 4


def test_cli_and_refusals(base_dir: Path, tmp_path: Path) -> None:
    with pytest.raises(ToolError):
        build_multi([base_dir], tmp_path / "x", synthetic_config(), ["Q1_2026", "Q2_2026"])
    with pytest.raises(ToolError):
        build_multi([base_dir], tmp_path / "x", synthetic_config(), ["Q1_2026", "Q2_2026", "Q2_2026"])
    assert main(["compare", "--input", str(base_dir), "--a", "Q1_2026", "--b", "Q2_2026", "--c", "Q2_2026",
                 "--out", str(tmp_path / "y")]) == 2
