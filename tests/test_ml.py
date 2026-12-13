"""Optional ML (section 9): families, unusual combinations, forecast."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from conftest import synthetic_config

from alert_analysis.ml_families import OVERRIDES_CSV, assign_families, clean_text, family_rollup, keyword_families
from alert_analysis.ml_forecast import backtest, forecast_series, forecasts
from alert_analysis.ml_unusual import unusual_combinations
from alert_analysis.pipeline import Context, run_pipeline
from alert_analysis.synthetic import WORDS

CONFIG = synthetic_config()
RULE = CONFIG["ml"]["forecast"]


def test_clean_text_drops_id_tokens() -> None:
    assert clean_text(pd.Series(["Disk FULL on host-01a node7 /var"])).iloc[0] == "disk full on host- /var"


def test_clustering_recovers_planted_words(base_ctx, base_dir: Path) -> None:
    families, method = assign_families(base_ctx.panel, CONFIG, base_dir)
    assert method.startswith("TF-IDF clustering (KMeans, k = 11")
    families["word"] = families["alert_description"].str.split(" ", n=3).str[3].str.replace(" renamed", "")
    assert families.groupby("family")["word"].nunique().eq(1).all()
    assert families["word"].nunique() == families["family"].nunique() == len(WORDS)
    again, _ = assign_families(base_ctx.panel, CONFIG, base_dir)
    pd.testing.assert_frame_equal(families.drop(columns="word"), again)


def test_keyword_fallback_and_override(base_ctx, tmp_path: Path) -> None:
    config = dict(CONFIG, ml={**CONFIG["ml"], "families": {"min_alerts": 1000, "k_min": 3, "k_max": 12}})
    (tmp_path / OVERRIDES_CSV).write_text("alert_description,family\nSynthetic alert 011 disk usage,my family\n")
    families, method = assign_families(base_ctx.panel, config, tmp_path)
    assert method.startswith("keyword families")
    by_key = families.set_index("alert_key")
    assert by_key.loc["synthetic alert 011 disk usage", ["family", "method"]].tolist() == ["my family", "override"]
    assert by_key.loc["synthetic alert 022 disk usage", "family"] == "disk and storage"
    assert keyword_families(pd.Series(["nothing matches"]), {"x": ["disk"]}).iloc[0] == "other"


def test_family_rollup_shares(base_ctx, base_dir: Path) -> None:
    families, _ = assign_families(base_ctx.panel, CONFIG, base_dir)
    by_period, summary = family_rollup(base_ctx.panel, families, CONFIG)
    assert by_period.groupby("period_label")["share"].sum().round(9).eq(1).all()
    assert summary["share"].sum() == pytest.approx(1)


def test_unusual_combinations(base_ctx) -> None:
    flagged, note = unusual_combinations(base_ctx.panel, CONFIG)
    assert len(flagged) > 0 and note.startswith("IsolationForest over")
    assert flagged["anomaly_score"].is_monotonic_decreasing
    assert flagged["explanation"].str.contains(r"\((?:\+|-)\d+\.\d sd\)").all()
    again, _ = unusual_combinations(base_ctx.panel, CONFIG)
    pd.testing.assert_frame_equal(flagged, again)
    skipped, note = unusual_combinations(base_ctx.panel, dict(CONFIG, isolation_forest={"min_rows": 10_000, "contamination": 0.05}))
    assert skipped.empty and "at least 10000 needed" in note


def test_forecast_keeps_naive_without_a_better_method() -> None:
    x = np.arange(8) * 30.0
    step = np.array([10, 10, 10, 10, 50, 50, 50, 50.0])
    scores = backtest(x, step, RULE["min_train"], RULE["moving_average"]).set_index("method")
    assert scores.loc["naive", "mae"] == pytest.approx(10) and scores.loc["moving average", "mae"] == pytest.approx(20)
    result = forecast_series(x, step, 240.0, RULE)
    assert result["method"] == "naive" and result["forecast"] == 50 and result["low"] >= 0


def test_forecast_picks_trend_for_a_line() -> None:
    x = np.arange(8) * 30.0
    line = 5 + 2 * np.arange(8.0)
    result = forecast_series(x, line, 240.0, RULE)
    assert result["method"] == "Theil-Sen trend" and result["forecast"] == pytest.approx(21)
    scores = backtest(x, line, RULE["min_train"], RULE["moving_average"]).set_index("method")
    assert scores.loc["naive", "mae"] == pytest.approx(2) and scores.loc["Theil-Sen trend", "mae"] == pytest.approx(0, abs=1e-9)
    assert scores["tests"].eq(4).all()


def test_forecast_needs_enough_periods(base_ctx) -> None:
    table, note = forecasts(base_ctx.panel, CONFIG)
    assert table["series"].iloc[0] == "All alerts" and len(table) == 1 + RULE["top_alerts"]
    empty, note = forecasts(base_ctx.panel, dict(CONFIG, ml={**CONFIG["ml"], "forecast": {**RULE, "min_periods": 9}}))
    assert empty.empty and "at least 9 needed" in note


def test_ml_switch_off(base_dir: Path, tmp_path: Path) -> None:
    config = dict(CONFIG, ml={**CONFIG["ml"], "enabled": False})
    ctx = run_pipeline(Context([base_dir], tmp_path / "out", config))
    assert "alert_families" not in ctx.tables and ctx.charts.skipped["19_forecast"] == "optional ML switched off"
    assert "switched off" in (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
