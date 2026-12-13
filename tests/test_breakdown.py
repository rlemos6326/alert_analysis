"""Sheet 2 HIGH/LOW analysis (section 7)."""

import numpy as np
import pandas as pd
import pytest

from alert_analysis.breakdown import frequent_high, high_share_vs_mtta, mix_summary, severity_table, top_severity, totals_by_period
from alert_analysis.panel import derive_columns


def _panel(rows: list[tuple]) -> pd.DataFrame:
    """rows: (alert_key, high, low, mtta, mttr) for one 30-day period; frequency_count = high + low."""
    df = pd.DataFrame(rows, columns=["alert_key", "high", "low", "mean_mtta_minutes", "mean_mttr_minutes"]).astype(
        {"high": "float64", "low": "float64"})
    df["total_alerts"] = df["high"] + df["low"]
    df["frequency_count"] = df["total_alerts"]
    df["alert_description"] = df["alert_key"].str.upper()
    df["period_label"], df["days"], df["in_series"] = "P1", 30, True
    df["period_start"], df["period_end"], df["granularity"] = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-30"), "month"
    return derive_columns(df)


SMALL = _panel([("a", 20, 0, 5.0, 10.0), ("b", 0, 30, 20.0, 50.0), ("c", 6, 4, 8.0, 200.0), ("d", 9, 1, 3.0, 5.0),
                ("e", 1, 1, 40.0, 60.0), ("f", 0, 0, np.nan, np.nan)])


def test_totals_and_share() -> None:
    totals = totals_by_period(SMALL).iloc[0]
    assert (totals["high"], totals["low"], totals["total_alerts"]) == (36, 36, 72)
    assert totals["high_share"] == pytest.approx(0.5)


def test_severity_mix_and_flag() -> None:
    table = severity_table(SMALL, "P1", min_count=3, min_share=0.2).set_index("alert_key")
    assert "f" not in table.index
    assert table.loc["a", "severity_mix"] == "high_only" and table.loc["b", "severity_mix"] == "low_only"
    assert table.loc["c", "severity_mix"] == "mixed" and table.loc["c", "mixed_flag"]
    assert table.loc["d", "minority_share"] == pytest.approx(0.1) and not table.loc["d", "mixed_flag"]
    assert not table.loc["e", "mixed_flag"]
    summary = mix_summary(severity_table(SMALL, "P1", 3, 0.2)).set_index("severity_mix")
    assert summary.loc["mixed", "alerts"] == 3 and summary.loc["mixed", "flagged_mixed"] == 1


def test_top_high_pareto() -> None:
    top = top_severity(severity_table(SMALL, "P1", 3, 0.2), "high", 10)
    assert top["alert_key"].tolist() == ["a", "d", "c", "e"]
    assert top["share"].iloc[0] == pytest.approx(20 / 36) and top["cum_share"].iloc[-1] == pytest.approx(1)


def test_frequent_high_marks_fast_fix() -> None:
    top = frequent_high(severity_table(SMALL, "P1", 3, 0.2), 10).set_index("alert_key")
    assert top.loc["a", "fast_fix"] and top.loc["d", "fast_fix"] and not top.loc["c", "fast_fix"]


def test_spearman_needs_enough_alerts() -> None:
    assert np.isnan(high_share_vs_mtta(severity_table(SMALL, "P1", 3, 0.2))["rho"])
    rows = [(f"x{i}", i, 10 - i, float(i), 50.0) for i in range(1, 10)]
    result = high_share_vs_mtta(severity_table(_panel(rows), "P1", 3, 0.2))
    assert result["n"] == 9 and result["rho"] == pytest.approx(1.0)


def test_synthetic_mixed_alert_flagged(base_ctx) -> None:
    table = severity_table(base_ctx.panel, "September_2026", 3, 0.2)
    flagged = table.loc[table["mixed_flag"], "alert_key"].tolist()
    assert len(flagged) == 1 and flagged[0].startswith("synthetic alert 008")
