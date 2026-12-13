"""Trends and anomalies (sections 8.4, 8.5)."""

import numpy as np
import pandas as pd
import pytest
from conftest import synthetic_config

from alert_analysis.anomalies import alert_anomalies, flag, portfolio_anomalies, robust_scores
from alert_analysis.scoreboard import scoreboard_wide
from alert_analysis.trends import alert_trends, chronic_offenders, seasonality_note, trend_stats

CONFIG = synthetic_config()
X = np.arange(8) * 30.0


def _label(y: list[float], n_test: int = 6, min_abs: float = 3) -> dict:
    return trend_stats(X[: len(y)], np.array(y, dtype="float64"), dict(CONFIG, min_periods_for_trend_test=n_test), min_abs)


def test_trend_labels() -> None:
    assert _label([10, 15, 20, 25, 30, 35, 40, 45])["trend"] == "rising"
    assert _label([45, 40, 35, 30, 25, 20, 15, 10])["trend"] == "falling"
    assert _label([20, 21, 19, 20, 22, 19, 21, 20])["trend"] == "no clear trend"
    assert _label([20, 20, 20, 20, 20, 20])["trend"] == "no clear trend"


def test_trend_guards() -> None:
    assert _label([10, 20])["trend"] == "insufficient data"
    assert _label([10, 20, 30, 40])["trend"] == "rising (direction only, 4 periods)"
    assert np.isnan(_label([10, 20, 30, 40])["p_value"])
    assert _label([0.3, 0.3, 0.6, 0.6, 0.3, 0.7, 1.0, 1.0])["direction"] == "flat"
    assert _label([10, np.nan, 20])["n_periods"] == 2


def test_slope_units() -> None:
    stats = _label([10, 15, 20, 25, 30, 35, 40, 45])
    assert stats["slope_per_30d"] == pytest.approx(5)
    assert stats["pct_of_mean_per_30d"] == pytest.approx(5 / 27.5 * 100)
    assert stats["fitted_change"] == pytest.approx(35)


def test_robust_z_uses_prior_history_only() -> None:
    scores = robust_scores(np.array([10, 11, 9, 10, 50, 10.0]), min_history=4)
    assert scores["position"].tolist() == [4, 5]
    spike = scores.iloc[0]
    assert spike["history_median"] == 10 and spike["mad"] == pytest.approx(0.5)
    assert spike["robust_z"] == pytest.approx(0.6745 * 40 / 0.5)
    assert scores.iloc[1]["history_median"] == 10 and scores.iloc[1]["mad"] == 1.0


def test_flag_rules() -> None:
    config = dict(CONFIG, robust_z_threshold=3.5, min_rel_change=0.25)
    spike = flag(robust_scores(np.array([10, 11, 9, 10, 50.0]), 4), True, 3, config)
    assert spike["flagged"].tolist() == [True]
    small = flag(robust_scores(np.array([1, 1.1, 0.9, 1, 2.0]), 4), True, 3, config)
    assert small["flagged"].tolist() == [False]
    flat_history = flag(robust_scores(np.array([10, 10, 10, 10, 20.0]), 4), True, 3, config)
    assert flat_history["method"].tolist() == ["MAD is 0: change guards only"] and flat_history["flagged"].all()
    new = flag(robust_scores(np.array([0, 0, 0, 0, 30.0]), 4), True, 3, config)
    gone = flag(robust_scores(np.array([30, 31, 29, 30, 0.0]), 4), True, 3, config)
    assert not new["flagged"].any() and not gone["flagged"].any()


def test_synthetic_trends_and_anomalies(base_ctx) -> None:
    trends = alert_trends(base_ctx.panel, CONFIG)
    counts = trends[trends["metric"] == "count_per_30d"].set_index("alert_key")["trend"]
    labelled = counts[counts.isin(["rising", "falling"])]
    assert {k[:19]: v for k, v in labelled.items()} == {"synthetic alert 001": "rising", "synthetic alert 002": "falling"}
    flagged, summary = alert_anomalies(base_ctx.panel, CONFIG)
    found = set(zip(flagged["alert_key"].str[:19], flagged["metric"], flagged["period_label"]))
    assert found == {("synthetic alert 003", "count_per_30d", "September_2026"),
                     ("synthetic alert 004", "mean_mttr_minutes", "September_2026"),
                     ("synthetic alert 004", "mean_ttr_total_minutes", "September_2026")}
    assert summary["evaluated_points"] > 100
    assert portfolio_anomalies(scoreboard_wide(base_ctx.panel, CONFIG), CONFIG).empty


def test_top_k_cap(base_ctx) -> None:
    full, _ = alert_anomalies(base_ctx.panel, CONFIG)
    capped, _ = alert_anomalies(base_ctx.panel, dict(CONFIG, top_k_flags=1))
    assert len(capped) == 1 and capped.iloc[0].equals(full.iloc[0])
    assert full["burden_total_min"].is_monotonic_decreasing


def test_chronic_and_seasonality(base_ctx) -> None:
    chronic = chronic_offenders(base_ctx.panel, CONFIG)
    assert chronic["alert_key"].iloc[0].startswith("synthetic alert 011")
    assert (chronic["presence_share"] >= 0.75).all() and (chronic["top_share"] >= 0.5).all()
    assert "not assessed" in seasonality_note(base_ctx.panel)


def test_single_period_has_no_trends(tmp_path) -> None:
    panel = pd.DataFrame({"alert_key": ["a"], "alert_description": ["a"], "in_series": [True],
                          "period_start": [pd.Timestamp("2026-01-01")], "period_end": [pd.Timestamp("2026-01-31")],
                          "count_per_30d": [5.0], "mean_mtta_minutes": [1.0], "mean_mttr_minutes": [2.0],
                          "mean_ttr_total_minutes": [3.0]})
    assert set(alert_trends(panel, CONFIG)["trend"]) == {"insufficient data"}
