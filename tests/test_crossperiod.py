"""Scoreboard, movement and decomposition (sections 8.1 to 8.3)."""

import numpy as np
import pandas as pd
import pytest
from conftest import synthetic_config

from alert_analysis.decompose import check_identities, count_decomposition, rate_mix, time_decomposition
from alert_analysis.metrics import alert_table, period_kpis
from alert_analysis.movement import compare_periods, series_labels, wins_and_regressions
from alert_analysis.panel import derive_columns
from alert_analysis.scoreboard import label_change, scoreboard_long, scoreboard_wide

CONFIG = synthetic_config()


def _two_periods(rows: list[tuple]) -> pd.DataFrame:
    """rows: (alert_key, period, count, mtta, mttr) with periods 'A' (Jan) and 'B' (Feb), both 30 days."""
    df = pd.DataFrame(rows, columns=["alert_key", "period_label", "frequency_count", "mean_mtta_minutes", "mean_mttr_minutes"])
    df["frequency_count"] = df["frequency_count"].astype("float64")
    df["period_start"] = pd.to_datetime(df["period_label"].map({"A": "2026-01-01", "B": "2026-02-01"}))
    df["period_end"] = df["period_start"] + pd.Timedelta(days=29)
    df["days"], df["in_series"], df["granularity"] = 30, True, "month"
    df["alert_description"] = df["alert_key"]
    df["high"] = df["frequency_count"]
    df["low"] = 0.0
    df["total_alerts"] = df["frequency_count"]
    return derive_columns(df)


TWO = _two_periods([
    ("same", "A", 10, 5.0, 50.0), ("same", "B", 10, 10.0, 40.0),
    ("up", "A", 4, 20.0, 100.0), ("up", "B", 20, 20.0, 100.0),
    ("down", "A", 30, 2.0, 10.0), ("down", "B", 10, 2.0, 10.0),
    ("gone", "A", 6, 30.0, 300.0), ("gone", "B", 0, np.nan, np.nan),
    ("new", "A", 0, np.nan, np.nan), ("new", "B", 5, 60.0, 90.0),
    ("tiny", "A", 1, 5.0, 5.0), ("tiny", "B", 2, 5.0, 5.0),
])


def test_count_decomposition_sums_to_delta() -> None:
    table = count_decomposition(TWO, "A", "B").set_index("component")["alerts_per_30d"]
    assert table["new alerts"] == 5 and table["disappeared alerts"] == -6
    assert table["increases"] == 16 + 1 and table["decreases"] == -20
    assert table["end"] - table["start"] == pytest.approx(table.drop(["start", "end"]).sum(), abs=1e-9)


@pytest.mark.parametrize("column", ["mean_mtta_minutes", "mean_mttr_minutes", "mean_ttr_total_minutes"])
def test_rate_plus_mix_equals_change(column: str) -> None:
    totals, contrib = rate_mix(TWO, "A", "B", column)
    assert totals["rate"] + totals["mix"] == pytest.approx(totals["change"], abs=1e-9)
    assert contrib.set_index("alert_key").loc[["new", "gone"], "rate"].abs().max() == pytest.approx(0)


def test_rate_mix_matches_weighted_kpis() -> None:
    totals, _ = rate_mix(TWO, "A", "B", "mean_mtta_minutes")
    k0 = period_kpis(alert_table(TWO, "A", 3), 10, {})
    k1 = period_kpis(alert_table(TWO, "B", 3), 10, {})
    assert totals["before"] == pytest.approx(k0["weighted_mtta_minutes"])
    assert totals["after"] == pytest.approx(k1["weighted_mtta_minutes"])
    e2e, _ = rate_mix(TWO, "A", "B", "mean_ttr_total_minutes")
    assert e2e["after"] == pytest.approx(k1["weighted_e2e_minutes"])


def test_identities_hold_on_random_data() -> None:
    rng = np.random.default_rng(42)
    rows = []
    for i in range(40):
        for period in "AB":
            count = int(rng.integers(0, 50)) if rng.random() > 0.15 else 0
            mtta = rng.uniform(1, 60) if count else np.nan
            rows.append((f"k{i:02d}", period, count, mtta, rng.uniform(5, 500) if count else np.nan))
    panel = _two_periods(rows)
    times, _ = time_decomposition(panel, "A", "B")
    assert check_identities(count_decomposition(panel, "A", "B"), times) < 1e-9


def test_movement_statuses() -> None:
    config = dict(CONFIG, min_abs_change_per_30d=3, min_rel_change=0.25, min_abs_change_minutes=5, min_count_for_ranking=3)
    move = compare_periods(TWO, "A", "B", config).set_index("alert_key")
    assert move.loc["new", "status"] == "New" and move.loc["gone", "status"] == "Resolved"
    assert move.loc["up", "status"] == "Worsening" and move.loc["down", "status"] == "Improving"
    assert move.loc["same", "status"] == "Stable" and move.loc["tiny", "status"] == "Insufficient data"
    assert move.loc["same", "e2e_change"] == pytest.approx(-10) and move.loc["same", "time_status"] == "Stable"
    wins, regressions = wins_and_regressions(move.reset_index())
    assert set(wins["alert_key"]) == {"down", "gone"} and set(regressions["alert_key"]) == {"up", "new"}


def test_relative_guard_blocks_small_base_noise() -> None:
    panel = _two_periods([("x", "A", 3, 1.0, 1.0), ("x", "B", 5, 1.0, 1.0)])
    move = compare_periods(panel, "A", "B", dict(CONFIG, min_count_for_ranking=3))
    assert move.loc[0, "status"] == "Stable"


def test_label_change() -> None:
    change = pd.Series([-2.0, 0.1, 3.0, np.nan, 0.0])
    relative = pd.Series([-0.2, 0.01, 0.3, np.nan, 0.0])
    assert label_change(change, relative, 0.05).tolist() == ["improving", "flat", "worsening", "n/a", "flat"]


def test_scoreboard_references(base_ctx) -> None:
    wide = scoreboard_wide(base_ctx.panel, CONFIG)
    long = scoreboard_long(wide, CONFIG["kpi_flat_tolerance"]).set_index(["period_label", "kpi"])
    q1 = long.loc[("Q1_2026", "alerts_per_30d")]
    assert q1["year_ago_period"] == "Q1_2025" and q1["previous_period"] == "Q4_2025" and q1["baseline_period"] == "Q1_2025"
    sept = long.loc[("September_2026", "alerts_per_30d")]
    assert sept["year_ago_period"] == "" and sept["year_ago_status"] == "n/a"
    assert sept["value"] == pytest.approx(927)
    assert long.loc[("Q1_2025", "alerts_per_30d"), "previous_status"] == "n/a"


def test_synthetic_movement(base_ctx) -> None:
    labels = series_labels(base_ctx.panel)
    move = compare_periods(base_ctx.panel, labels[-2], labels[-1], CONFIG)
    status = move.set_index(move["alert_key"].str[:19])
    assert status.loc["synthetic alert 003", "status"] == "Worsening"
    assert status.loc["synthetic alert 004", "time_status"] == "Worsening"
    assert status.loc["synthetic alert 005", "status"] == "New"
    assert status.loc["synthetic alert 006", "status"] == "Resolved"
    baseline = compare_periods(base_ctx.panel, labels[0], labels[-1], CONFIG).set_index("alert_key")
    rising = next(k for k in baseline.index if k.startswith("synthetic alert 001"))
    falling = next(k for k in baseline.index if k.startswith("synthetic alert 002"))
    assert baseline.loc[rising, "status"] == "Worsening" and baseline.loc[falling, "status"] == "Improving"
