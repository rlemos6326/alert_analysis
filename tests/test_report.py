"""Recommendations, report outputs, HTML privacy scan, planted patterns and determinism (sections 10, 12, 16, 20.5)."""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from conftest import synthetic_config
from openpyxl import load_workbook

from alert_analysis.pipeline import Context, run_pipeline
from alert_analysis.priority import rank_component
from alert_analysis.recommend import weighted_after

OUTPUTS = ["summary.md", "report.html", "results.xlsx", "panel.csv", "run_log.txt", "config_used.yaml", "alias_suggestions.csv"]


@pytest.fixture(scope="module")
def report(base_dir: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Context, Path]:
    out = tmp_path_factory.mktemp("report") / "out"
    ctx = run_pipeline(Context([base_dir], out, synthetic_config()))
    return ctx, out


def test_outputs_exist_and_summary_has_no_nan(report) -> None:
    _, out = report
    for name in OUTPUTS[:4] + OUTPUTS[5:]:
        assert (out / name).stat().st_size > 0, name
    assert len(list((out / "charts").glob("*.png"))) == 19
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert not re.search(r"\bnan\b", summary, re.IGNORECASE)
    assert [line for line in summary.splitlines() if line.startswith("## ")] == [
        "## 1. Headline", "## 2. Scoreboard", "## 3. What improved and what got worse", "## 4. Most frequent alerts",
        "## 5. Highest MTTA", "## 6. Highest MTTR and longest end-to-end time", "## 7. Burden and Pareto: where effort pays off",
        "## 8. HIGH and LOW analysis", "## 9. Trends and patterns", "## 10. Anomalies and events",
        "## 11. Prioritized recommendations", "## 12. Data quality and caveats"]


def test_html_is_self_contained(report) -> None:
    _, out = report
    page = (out / "report.html").read_text(encoding="utf-8")
    for forbidden in ("http://", "https://", "<script src", "<link", "@import", "url(http"):
        assert forbidden not in page.casefold(), forbidden
    assert page.count('src="data:image/png;base64,') == 19


def test_planted_patterns_in_summary(report) -> None:
    _, out = report
    summary = (out / "summary.md").read_text(encoding="utf-8")
    section = {m.group(1): m.group(2) for m in re.finditer(r"## (\d+)\. [^\n]*\n(.*?)(?=\n## |\Z)", summary, re.S)}
    trends, anomalies, quality = section["9"], section["10"], section["12"]
    assert re.search(r"Synthetic alert 001 cpu load \| alerts per 30 days \| [\d.]+ \| [\d.]+ \| rising", trends)
    assert re.search(r"Synthetic alert 002 memory pressure \| alerts per 30 days \| -[\d.]+ \| [\d.]+ \| falling", trends)
    assert re.search(r"Synthetic alert 003 queue backlog \| alerts per 30 days \| September_2026", anomalies)
    assert re.search(r"Synthetic alert 004 latency \| MTTR \(min\) \| September_2026", anomalies)
    assert "Synthetic alert 005 error rate | New" in anomalies and "Synthetic alert 006 certificate expiry | Resolved" in anomalies
    assert re.search(r"renamed by aliases\.csv\. Alerts: synthetic alert 007 replication lag renamed", quality)
    assert "Synthetic alert 008 pod restart | 9 | 9" in section["8"]
    assert "duplicate rows" in quality and "synthetic alert 009 job failure" in quality
    assert "no data from 2026-08-01 to 2026-08-31" in quality
    assert "sum(frequency_count) = 884, sum(total_alerts) = 887" in quality
    assert "Top priority: Synthetic alert 001 cpu load" in section["1"]


def test_results_workbook(report) -> None:
    ctx, out = report
    wb = load_workbook(out / "results.xlsx")
    for sheet in ("recommendations", "priority", "scoreboard", "movement_vs_previous", "alert_trends", "anomalies", "data_quality"):
        assert sheet in wb.sheetnames, sheet
    assert wb.sheetnames[0] == "recommendations" and wb.sheetnames[-1] == "data_quality"
    ws = wb["scoreboard"]
    assert ws.freeze_panes == "A2" and ws["A1"].font.bold
    assert all(len(name) <= 31 for name in wb.sheetnames)


def _read_all(path: Path) -> dict[str, pd.DataFrame]:
    return pd.read_excel(path, sheet_name=None)


def test_two_runs_identical(base_dir: Path, report, tmp_path: Path) -> None:
    _, first = report
    run_pipeline(Context([base_dir], tmp_path / "again", synthetic_config()))
    assert (first / "summary.md").read_text(encoding="utf-8") == (tmp_path / "again" / "summary.md").read_text(encoding="utf-8")
    a, b = _read_all(first / "results.xlsx"), _read_all(tmp_path / "again" / "results.xlsx")
    assert list(a) == list(b)
    for name in a:
        pd.testing.assert_frame_equal(a[name], b[name], obj=name)


def test_recommendation_rules(report) -> None:
    ctx, _ = report
    recs = ctx.tables["recommendations"].set_index(ctx.tables["recommendations"]["alert_key"].str[:19])
    assert recs.loc["synthetic alert 001", "pattern"].startswith("Frequent and slow")
    assert "Noise" in recs.loc["synthetic alert 011", "pattern"]
    assert "Mixed severity" in recs.loc["synthetic alert 008", "pattern"]
    assert recs.loc["synthetic alert 005", "pattern"] == "New alert"
    assert "Recent jump" in recs.loc["synthetic alert 004", "pattern"]
    assert ctx.tables["recommendations"]["scope"].iloc[-1] == "portfolio"
    assert set(recs["confidence"]) <= {"High", "Medium", "Low"}
    for column in ("evidence", "actions", "what_if"):
        assert recs[column].str.len().min() > 10
    assert not recs["evidence"].str.contains(r"\bcause[sd]?\b", case=False).any()


def test_weighted_after_by_hand() -> None:
    alerts = pd.DataFrame({"alert_key": ["a", "b"], "frequency_count": [10.0, 30.0], "mean_mttr_minutes": [100.0, 20.0]})
    before, after = weighted_after(alerts, "mean_mttr_minutes", ["a"], 50.0)
    assert before == pytest.approx((1000 + 600) / 40) and after == pytest.approx((500 + 600) / 40)
    assert weighted_after(alerts, "mean_mttr_minutes", ["b"], 50.0)[1] == pytest.approx(before)


def test_rank_component() -> None:
    assert rank_component(pd.Series([0.0, 0.0, 5.0, 5.0, 2.0])).tolist() == [0.0, 0.0, 1.0, 1.0, 0.6]
    assert rank_component(pd.Series([np.nan, 1.0])).tolist() == [0.0, 1.0]


@pytest.mark.parametrize("only", ["frequency", "breakdown"])
def test_only_runs_still_write_a_summary(only: str, base_dir: Path, tmp_path: Path) -> None:
    run_pipeline(Context([base_dir], tmp_path / "out", synthetic_config(), only=only))
    summary = (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
    assert f"Not run (--only {only})" in summary and not re.search(r"\bnan\b", summary, re.IGNORECASE)
