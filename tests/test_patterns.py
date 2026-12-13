"""Per-quarter patterns: correlation math, guards, outputs, privacy and determinism."""

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from alert_analysis.errors import ToolError
from conftest import synthetic_config
from scipy.stats import spearmanr

from alert_analysis.cli import main
from alert_analysis.patterns import (MIN_ALERTS, build_patterns, concentration, correlation_table, double_trouble,
                                     period_frame, persistence, shift_table)
from alert_analysis.patterns_report import write_patterns
from alert_analysis.synthetic import SENTINEL, write_dataset


def _panel(n: int = 12) -> pd.DataFrame:
    """Planted: MTTR rises with count; HIGH share falls with count; MTTA is unrelated."""
    count = np.arange(5, 5 + n * 5, 5, dtype="float64")
    return pd.DataFrame({
        "period_label": "P", "alert_key": [f"a{i:02d}" for i in range(n)], "alert_description": [f"alert {i}" for i in range(n)],
        "frequency_count": count, "mean_mtta_minutes": [7, 3, 9, 4, 8, 2, 6, 5, 1, 10, 12, 11][:n],
        "mean_mttr_minutes": count * 2 + 20.0, "high_share": 1 - count / count.max() * 0.9,
    })


def test_planted_correlations_are_found() -> None:
    frame = period_frame(_panel(), "P")
    corr = correlation_table(frame, "P", 3).set_index(["var_x", "var_y"])
    assert corr.loc[("frequency_count", "mean_mttr_minutes"), "rho"] == pytest.approx(1.0)
    assert corr.loc[("frequency_count", "high_share"), "rho"] == pytest.approx(-1.0)
    assert corr.loc[("frequency_count", "mean_mttr_minutes"), "pattern"]
    assert abs(corr.loc[("frequency_count", "mean_mtta_minutes"), "rho"]) < 0.4
    assert not corr.loc[("frequency_count", "mean_mtta_minutes"), "pattern"]


def test_rho_matches_scipy_on_hand_selected_values() -> None:
    frame = period_frame(_panel(), "P")
    corr = correlation_table(frame, "P", 3).set_index(["var_x", "var_y"])
    expect = spearmanr(frame["frequency_count"], frame["mean_mtta_minutes"])
    assert corr.loc[("frequency_count", "mean_mtta_minutes"), "rho"] == pytest.approx(expect.statistic)
    assert corr.loc[("frequency_count", "mean_mtta_minutes"), "p_value"] == pytest.approx(expect.pvalue)


def test_pairs_tied_by_definition_are_never_a_pattern() -> None:
    corr = correlation_table(period_frame(_panel(), "P"), "P", 3)
    tied = corr[corr["by_definition"]]
    assert len(tied) == 3 and not tied["pattern"].any()


def test_min_count_rule_and_min_alerts_guard() -> None:
    frame = period_frame(_panel(), "P")
    assert correlation_table(frame, "P", 3)["n_alerts"].max() == 12
    assert correlation_table(frame, "P", 30)["n_alerts"].max() == len(frame[frame["frequency_count"] >= 30])
    few = correlation_table(frame.head(MIN_ALERTS - 1), "P", 3)
    assert few["rho"].isna().all() and not few["pattern"].any()


def test_negative_repair_time_is_missing_not_zero() -> None:
    panel = _panel()
    panel.loc[0, "mean_mtta_minutes"] = panel.loc[0, "mean_mttr_minutes"] + 5
    frame = period_frame(panel, "P")
    assert frame.loc[frame["alert_key"] == "a00", "repair_minutes"].isna().all()
    assert frame["repair_minutes"].isna().sum() == 1


def test_concentration_and_double_trouble() -> None:
    frame = period_frame(_panel(), "P")
    conc = concentration(frame, 3, [0.5, 0.8])
    top3 = np.sort(frame["frequency_count"])[::-1][:3].sum() / frame["frequency_count"].sum()
    assert conc["top_n_share"] == pytest.approx(top3)
    assert conc["alerts_for_50pct"] <= conc["alerts_for_80pct"] <= conc["alerts_fired"]
    trouble = double_trouble(frame, 3)
    med_c, med_t = frame["frequency_count"].median(), frame["mean_mttr_minutes"].median()
    assert set(trouble["alert_key"]) == set(frame[(frame["frequency_count"] > med_c) & (frame["mean_mttr_minutes"] > med_t)]["alert_key"])


def test_shift_and_persistence() -> None:
    first = correlation_table(period_frame(_panel(), "P"), "P", 3)
    flipped = _panel().assign(period_label="Q", mean_mttr_minutes=lambda d: 500.0 - d["frequency_count"])
    second = correlation_table(period_frame(flipped, "Q"), "Q", 3)
    shifts = shift_table(first, second).set_index(["var_x", "var_y"])
    assert shifts.loc[("frequency_count", "mean_mttr_minutes"), "shifted"]
    assert shifts.loc[("frequency_count", "mean_mttr_minutes"), "delta_rho"] == pytest.approx(-2.0)
    same = persistence(period_frame(_panel(), "P"), period_frame(_panel().assign(period_label="Q"), "Q"), 3)
    assert same["count_rho"] == pytest.approx(1.0)


@pytest.fixture(scope="module")
def built(base_dir: Path, tmp_path_factory: pytest.TempPathFactory):
    out = tmp_path_factory.mktemp("patterns") / "out"
    res = build_patterns([base_dir], out, synthetic_config(), "Q1_2026", "Q2_2026")
    return res, write_patterns(res, out), out


def test_outputs_exist_and_have_no_nan_text(built) -> None:
    _, paths, out = built
    assert all(p.exists() and p.stat().st_size > 0 for p in paths)
    names = {p.name for p in paths}
    assert {"patterns.md", "patterns.xlsx", "Q1_2026_correlations.png", "Q2_2026_count_vs_mttr.png",
            "Q1_2026_pareto.png", "shift_between_periods.png"} <= names
    text = (out / "patterns.md").read_text(encoding="utf-8")
    assert not re.search(r"\bnan\b", text.lower())
    assert "## Q1_2026" in text and "## Q2_2026" in text and "## Caveats" in text


def test_dashboard_page_is_self_contained_and_shows_every_section(built) -> None:
    _, paths, out = built
    assert paths[0].name == "dashboard.html"
    page = paths[0].read_text(encoding="utf-8")
    for needle in ("<h2>Q1_2026</h2>", "<h2>Q2_2026</h2>", "Caveats", "Frequent and slow alerts", "<table>", "<li>"):
        assert needle in page, needle
    assert page.count("data:image/png;base64,") >= 7
    stripped = re.sub(r"base64,[A-Za-z0-9+/=]+", "", page)
    assert not re.search(r"\bnan\b", stripped.lower())
    assert "<script" not in stripped and "http://" not in stripped and "https://" not in stripped and "<link" not in stripped
    assert "charts/" not in stripped.replace("alt=", "")  # images are embedded, not linked


def test_periods_are_analyzed_separately(built) -> None:
    res = built[0]
    corr = res.tables["correlations"]
    assert set(corr["period"]) == {"Q1_2026", "Q2_2026"}
    for label in res.periods:
        frame = res.frames[label]
        eligible = frame[frame["frequency_count"] >= 3]
        row = corr[(corr["period"] == label) & (corr["var_x"] == "frequency_count") & (corr["var_y"] == "mean_mttr_minutes")].iloc[0]
        pair = eligible[["frequency_count", "mean_mttr_minutes"]].dropna()
        assert row["rho"] == pytest.approx(spearmanr(pair.iloc[:, 0], pair.iloc[:, 1]).statistic)


def test_cli_patterns_deterministic_and_offline(base_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("alert_analysis.cli.load_config", lambda path=None: synthetic_config())
    texts = []
    for run in ("one", "two"):
        out = tmp_path / run
        assert main(["patterns", "--input", str(base_dir), "--a", "Q1_2026", "--b", "Q2_2026", "--out", str(out)]) == 0
        texts.append((out / "patterns.md").read_text(encoding="utf-8"))
        assert pd.read_excel(out / "patterns.xlsx", sheet_name=None).keys()
    assert texts[0] == texts[1]


def test_cli_patterns_refuses_unknown_period(base_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("alert_analysis.cli.load_config", lambda path=None: synthetic_config())
    assert main(["patterns", "--input", str(base_dir), "--a", "Q1_2026", "--b", "Q9_2026", "--out", str(tmp_path / "x")]) == 2


def test_sentinel_not_in_patterns_log_or_terminal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    data = write_dataset(tmp_path / "data", sentinel=True)
    monkeypatch.setattr("alert_analysis.cli.load_config", lambda path=None: synthetic_config())
    out = tmp_path / "out"
    assert main(["patterns", "--input", str(data), "--a", "Q1_2026", "--b", "Q2_2026", "--out", str(out)]) == 0
    captured = capsys.readouterr()
    assert SENTINEL not in captured.out and SENTINEL not in captured.err
    assert SENTINEL not in (out / "run_log.txt").read_text(encoding="utf-8")


def test_combined_upper_right_matches_hand_computed(built) -> None:
    res, _, out = built
    comb = res.tables["combined_alerts"].set_index("alert_key")
    panel = res.ctx.panel
    key = comb.index[0]
    rows = panel[(panel["alert_key"] == key) & (panel["frequency_count"] > 0)]
    known = rows.dropna(subset=["mean_mttr_minutes"])
    assert comb.loc[key, "frequency_count"] == rows["frequency_count"].sum()
    expect = (known["mean_mttr_minutes"] * known["frequency_count"]).sum() / known["frequency_count"].sum()
    assert comb.loc[key, "mean_mttr_minutes"] == pytest.approx(expect)
    quad = res.tables["combined_upper_right"]
    assert len(quad) and (quad["frequency_count"] > res.combined["cut_count"]).all()
    assert (quad["mean_mttr_minutes"] > res.combined["cut_mttr"]).all()
    assert quad["burden_mttr_min"].is_monotonic_decreasing
    for name in ("combined_upper_right.md", "combined_upper_right.xlsx", "charts/combined_upper_right.png"):
        assert (out / name).stat().st_size > 0
    assert not re.search(r"\bnan\b", (out / "combined_upper_right.md").read_text().lower())


def test_single_period_has_no_comparison_and_matches_two_period_run(built, base_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "single"
    res = build_patterns([base_dir], out, synthetic_config(), "Q1_2026")
    paths = write_patterns(res, out)
    assert res.periods == ["Q1_2026"] and "comparison" not in res.findings
    assert "correlation_shift" not in res.tables
    names = {p.name for p in paths}
    assert "shift_between_periods.png" not in names and "Q1_2026_correlations.png" in names
    assert "compared with" not in (out / "patterns.md").read_text(encoding="utf-8")
    both = built[0].tables["correlations"]
    pd.testing.assert_frame_equal(res.tables["correlations"].reset_index(drop=True),
                                  both[both["period"] == "Q1_2026"].reset_index(drop=True))


def test_cli_single_period_and_unknown_period(base_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("alert_analysis.cli.load_config", lambda path=None: synthetic_config())
    out = tmp_path / "one"
    assert main(["patterns", "--input", str(base_dir), "--a", "July_2026", "--out", str(out)]) == 0
    assert (out / "patterns.md").stat().st_size > 0
    assert main(["patterns", "--input", str(base_dir), "--a", "Nov_2031", "--out", str(tmp_path / "x")]) == 2


@pytest.fixture(scope="module")
def built3(base_dir: Path, tmp_path_factory: pytest.TempPathFactory):
    out = tmp_path_factory.mktemp("patterns3") / "out"
    res = build_patterns([base_dir], out, synthetic_config(), "Q1_2025", "Q2_2025", "Q3_2025")
    return res, write_patterns(res, out), out


def test_three_periods_compare_consecutive_pairs_and_trend(built3) -> None:
    res, paths, out = built3
    assert res.pairs == [("Q1_2025", "Q2_2025"), ("Q2_2025", "Q3_2025")]
    assert "comparison Q1_2025 to Q2_2025" in res.findings and "comparison Q2_2025 to Q3_2025" in res.findings
    trend = res.tables["correlation_trend"]
    assert {"rho_Q1_2025", "rho_Q2_2025", "rho_Q3_2025", "rho_range", "moved"} <= set(trend.columns)
    assert not trend.empty and (trend["rho_range"].dropna() >= 0).all()
    names = {p.name for p in paths}
    assert {"correlation_trend.png", "shift_Q1_2025_to_Q2_2025.png", "shift_Q2_2025_to_Q3_2025.png"} <= names
    assert all(p.exists() and p.stat().st_size > 0 for p in paths)
    md = (out / "patterns.md").read_text(encoding="utf-8")
    assert "Q2_2025 compared with Q3_2025" in md and "Frequent and slow in every period" in md
    page = re.sub(r"base64,[A-Za-z0-9+/=]+", "", (out / "dashboard.html").read_text(encoding="utf-8"))
    assert not re.search(r"\bnan\b", page.lower())


def test_persistent_alerts_are_frequent_and_slow_in_every_period(built3) -> None:
    res = built3[0]
    persistent = res.tables["persistent_all_periods"]
    for label in res.periods:
        troubled = set(res.tables[f"high_count_high_mttr_{label}"[:31]]["alert_key"])
        assert set(persistent["alert_key"]) <= troubled
    assert persistent["burden_mttr_min"].is_monotonic_decreasing or persistent.empty


def test_further_period_without_second_is_refused(base_dir: Path, tmp_path: Path) -> None:
    with pytest.raises(ToolError):
        build_patterns([base_dir], tmp_path / "o", synthetic_config(), "Q1_2025", None, "Q3_2025")
