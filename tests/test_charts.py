"""Phase 2 charts and the frequency stage (section 11, charts 1 to 7)."""

from pathlib import Path

import pandas as pd
from conftest import synthetic_config

from alert_analysis.pipeline import Context, run_pipeline
from alert_analysis.synthetic import write_dataset

EXPECTED = ["01_pareto_counts", "02_top_frequency", "03_top_mtta", "04_top_mttr", "05_burden_split",
            "06_frequency_vs_mttr", "07_mtta_vs_mttr", "08_high_low_top", "09_high_share_histogram"]
CROSS = ["10_kpi_trends", "11_heatmap", "12_small_multiples", "13_rank_bump", "14_count_waterfall", "15_rate_vs_mix",
         "16_anomalies", "17_severity_share", "18_wins_regressions", "19_forecast"]


def test_all_frequency_charts_drawn(base_dir: Path, tmp_path: Path) -> None:
    ctx = run_pipeline(Context([base_dir], tmp_path / "out", synthetic_config()))
    assert sorted(ctx.charts.drawn) == EXPECTED + CROSS and not ctx.charts.skipped
    for path, title in ctx.charts.drawn.values():
        assert path.stat().st_size > 10_000 and title and "nan" not in title.casefold()
    assert (tmp_path / "out" / "results.xlsx").stat().st_size > 0
    by_period = tmp_path / "out" / "charts" / "by_period"
    assert ctx.latest in {p.name for p in by_period.iterdir()}
    for folder in by_period.iterdir():
        assert sorted(f.stem for f in folder.glob("*.png")) == EXPECTED


def test_charts_skipped_with_reason_when_too_few_alerts(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    for path in folder.glob("*.xlsx"):
        if "September_2026" not in path.name:
            path.unlink()
    ctx = run_pipeline(Context([folder], tmp_path / "out", synthetic_config(min_count_for_ranking=10_000)))
    assert {"03_top_mtta", "06_frequency_vs_mttr"} <= set(ctx.charts.skipped)
    assert all(reason for reason in ctx.charts.skipped.values())
    assert not any((tmp_path / "out" / "charts" / f"{name}.png").exists() for name in ctx.charts.skipped)
    assert "01_pareto_counts" in ctx.charts.drawn


def test_only_breakdown_skips_frequency(base_dir: Path, tmp_path: Path) -> None:
    ctx = run_pipeline(Context([base_dir], tmp_path / "out", synthetic_config(), only="breakdown"))
    assert sorted(ctx.charts.drawn) == EXPECTED[7:] + CROSS and "alerts" not in ctx.tables and "severity" in ctx.tables


def test_only_frequency_skips_breakdown(base_dir: Path, tmp_path: Path) -> None:
    ctx = run_pipeline(Context([base_dir], tmp_path / "out", synthetic_config(), only="frequency"))
    assert sorted(ctx.charts.drawn) == EXPECTED[:7] + CROSS and "severity" not in ctx.tables


def test_breakdown_charts_skipped_without_breakdown_sheet(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data", "split_workbooks")
    next(folder.glob("*September_2026_breakdown.xlsx")).unlink()
    ctx = run_pipeline(Context([folder], tmp_path / "out", synthetic_config()))
    assert set(EXPECTED[7:]) <= set(ctx.charts.skipped)
    assert set(EXPECTED[:7]) <= set(ctx.charts.drawn)


def test_latest_uses_series_with_overlap(tmp_path: Path) -> None:
    ctx = run_pipeline(Context([write_dataset(tmp_path / "data", overlap=True)], tmp_path / "out", synthetic_config()))
    assert ctx.latest == "September_2026"
    kpis = ctx.tables["kpis_by_period"]
    assert "March_2026" in kpis["period_label"].tolist()
    assert not kpis.set_index("period_label").loc["March_2026", "in_series"]
    assert pd.api.types.is_bool_dtype(kpis["in_series"])


def test_single_period_skips_cross_period(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    for path in folder.glob("*.xlsx"):
        if "September_2026" not in path.name:
            path.unlink()
    ctx = run_pipeline(Context([folder], tmp_path / "out", synthetic_config()))
    assert all(ctx.charts.skipped[name] == "needs at least 2 periods in the trend series" for name in CROSS[:-1])
    assert ctx.charts.skipped["19_forecast"].startswith("Forecast not run: 1 periods")
    assert "needs at least 2 periods" in ctx.notes["cross_period"] and "scoreboard" not in ctx.tables


def test_short_history_skips_anomaly_chart(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    for path in folder.glob("*.xlsx"):
        if "2025" in path.name:
            path.unlink()
    ctx = run_pipeline(Context([folder], tmp_path / "out", synthetic_config()))
    assert ctx.charts.skipped == {"16_anomalies": "no anomalies flagged",
                                  "19_forecast": "Forecast not run: 4 periods, at least 8 needed"}
    assert set(ctx.tables["alert_trends"]["trend"]) <= {"insufficient data"} | {
        t for t in ctx.tables["alert_trends"]["trend"] if "direction only" in t}


def test_burden_chart_uses_mttr_when_mtta_exceeds_it(tmp_path: Path) -> None:
    from alert_analysis.charts_frequency import burden_chart

    top = pd.DataFrame({"alert_description": ["a"], "burden_mtta_min": [124 * 5775.15], "burden_mttr_min": [124 * 1279.69],
                        "burden_total_min": [124 * 1279.69]})
    title = burden_chart(top, 124 * 1279.69, "July_2026", 1, tmp_path / "c.png")
    assert "100%" in title and (tmp_path / "c.png").stat().st_size > 0


def test_mtta_above_mttr_is_reported() -> None:
    from alert_analysis.quality import DataQuality
    from alert_analysis.validate import check_panel

    panel = pd.DataFrame({"period_label": ["July_2026"] * 2, "period_start": pd.to_datetime(["2026-07-01"] * 2),
                          "alert_key": ["a", "b"], "frequency_count": [124.0, 5.0],
                          "high": [1.0, 1.0], "low": [123.0, 4.0], "total_alerts": [124.0, 5.0],
                          "mean_mtta_minutes": [5775.15, 10.0], "mean_mttr_minutes": [1279.69, 20.0]})
    rows = pd.DataFrame(columns=["period_label", "alert_key"])
    dq = DataQuality()
    check_panel(panel, rows, rows, dq)
    found = [f for f in dq.findings if f.check == "MTTA above MTTR"]
    assert len(found) == 1 and found[0].alerts == ["a"]
