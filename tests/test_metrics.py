"""Sheet 1 metrics and rankings (section 6) on small hand-made frames and on the synthetic panel."""

import numpy as np
import pandas as pd
import pytest

from alert_analysis.metrics import alert_table, alerts_to_reach, gini, kpis_by_period, latest_label, pareto, period_kpis, weighted_mean
from alert_analysis.panel import derive_columns
from alert_analysis.rankings import classify, rankings


def _panel(rows: list[tuple]) -> pd.DataFrame:
    """rows: (alert_key, count, mtta, mttr) for one 30-day period."""
    df = pd.DataFrame(rows, columns=["alert_key", "frequency_count", "mean_mtta_minutes", "mean_mttr_minutes"])
    df["alert_description"] = df["alert_key"].str.upper()
    df["period_label"], df["days"], df["in_series"] = "P1", 30, True
    df["period_start"], df["period_end"] = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-30")
    df["granularity"] = "month"
    df["high"] = df["low"] = df["total_alerts"] = np.nan
    return derive_columns(df)


SMALL = _panel([("a", 10, 2.0, 30.0), ("b", 5, 10.0, 60.0), ("c", 1, 50.0, 500.0), ("d", 4, np.nan, 20.0), ("e", 0, np.nan, np.nan)])


def test_weighted_mean_by_hand() -> None:
    alerts = alert_table(SMALL, "P1", 3)
    kpis = period_kpis(alerts, top_n=2, targets={})
    assert kpis["weighted_mtta_minutes"] == pytest.approx((10 * 2 + 5 * 10 + 1 * 50) / 16)
    assert kpis["weighted_mttr_minutes"] == pytest.approx((10 * 30 + 5 * 60 + 500 + 4 * 20) / 20)
    assert kpis["total_alerts"] == 20 and kpis["distinct_alerts"] == 4
    assert kpis["unweighted_mean_of_alert_mtta"] == pytest.approx((2 + 10 + 50) / 3)


def test_weighted_e2e_equals_mttr_and_ack_share_is_mtta_over_mttr() -> None:
    kpis = period_kpis(alert_table(SMALL, "P1", 3), top_n=2, targets={})
    w_mtta = (10 * 2 + 5 * 10 + 50) / 16
    w_mttr = (10 * 30 + 5 * 60 + 500) / 16
    assert kpis["weighted_e2e_minutes"] == pytest.approx((10 * 30 + 5 * 60 + 500 + 4 * 20) / 20)
    assert kpis["ack_share"] == pytest.approx(w_mtta / w_mttr)
    weighted_e2e = weighted_mean(SMALL["mean_ttr_total_minutes"], SMALL["frequency_count"])
    assert kpis["weighted_e2e_minutes"] == pytest.approx(weighted_e2e)


def test_concentration() -> None:
    kpis = period_kpis(alert_table(SMALL, "P1", 3), top_n=2, targets={"mtta_minutes": 5, "mttr_minutes": None})
    assert kpis["top_n_share"] == pytest.approx(15 / 20)
    assert kpis["hhi"] == pytest.approx(sum((c / 20) ** 2 for c in (10, 5, 1, 4)))
    assert kpis["long_tail_alerts"] == 1
    assert kpis["alerts_over_mtta_target"] == 2 and "alerts_over_mttr_target" not in kpis
    assert gini(pd.Series([5, 5, 5])) == pytest.approx(0)
    assert gini(pd.Series([0, 0, 9])) == pytest.approx(2 / 3)


def test_pareto() -> None:
    table = pareto(alert_table(SMALL, "P1", 3), "frequency_count")
    assert table["alert_key"].tolist() == ["a", "b", "d", "c"]
    assert table["cum_share"].iloc[-1] == pytest.approx(1)
    assert alerts_to_reach(table, 0.5) == 1 and alerts_to_reach(table, 0.8) == 3


def test_rankings_order_and_min_count() -> None:
    ranks = rankings(alert_table(SMALL, "P1", 3), top_n=10, min_count=3)
    assert ranks["frequency"]["alert_key"].tolist() == ["a", "b", "d", "c"]
    assert ranks["mttr_mean"]["alert_key"].tolist() == ["b", "a", "d"]
    assert "c" not in ranks["mtta_mean"]["alert_key"].tolist()
    assert ranks["mtta_mean"]["alert_key"].tolist() == ["b", "a"]
    assert ranks["low_sample"]["alert_key"].tolist() == ["c"]
    assert ranks["e2e_burden"]["rank"].tolist() == [1, 2, 3]


def test_ties_break_on_alert_key() -> None:
    tied = _panel([("z", 5, 1.0, 10.0), ("m", 5, 1.0, 10.0), ("a", 5, 1.0, 10.0)])
    assert rankings(alert_table(tied, "P1", 3), 10, 3)["frequency"]["alert_key"].tolist() == ["a", "m", "z"]


def test_quadrants() -> None:
    df = _panel([("fs", 50, 5.0, 300.0), ("ff", 60, 5.0, 10.0), ("rs", 5, 30.0, 400.0), ("rf", 4, 30.0, 5.0), ("mid", 20, 10.0, 100.0)])
    table, cuts = classify(alert_table(df, "P1", 3), "median")
    assert cuts["frequency_count"] == 20 and cuts["mean_mttr_minutes"] == 100
    quadrant = table.set_index("alert_key")["quadrant"]
    assert quadrant["fs"] == "Frequent and slow" and quadrant["ff"] == "Frequent and fast"
    assert quadrant["rs"] == "Rare and slow" and quadrant["rf"] == "Rare and fast"
    assert table.set_index("alert_key").loc["rs", "response_profile"].startswith("Both high")


def test_synthetic_planted_patterns(base_ctx) -> None:
    panel = base_ctx.panel
    label = latest_label(panel)
    assert label == "September_2026"
    alerts = alert_table(panel, label, 3)
    ranks = rankings(alerts, 10, 3)
    assert ranks["frequency"]["alert_key"].iloc[0].startswith("synthetic alert 011")
    assert ranks["mttr_burden"]["alert_key"].str.startswith("synthetic alert 001").any()
    table, _ = classify(alerts, "median")
    quadrant = table.set_index(table["alert_key"].str[:19])["quadrant"]
    assert quadrant["synthetic alert 011"] == "Frequent and fast"
    assert quadrant["synthetic alert 001"] == "Frequent and slow"
    kpis = kpis_by_period(panel, {"min_count_for_ranking": 3, "top_n": 10, "targets": {}})
    assert kpis["period_label"].tolist()[-1] == "September_2026" and kpis["alerts_per_30d"].notna().all()
