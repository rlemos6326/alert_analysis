"""MTTA coverage: the table, the warning and the dashboard section."""

import pandas as pd
import pytest

from alert_analysis.coverage import coverage_notes, mtta_coverage
from alert_analysis.quality import DataQuality
from alert_analysis.validate import check_panel


def _panel() -> pd.DataFrame:
    """Q1: 8 of 10 alerts have no MTTA, and those resolve faster. Q2: everything has an MTTA."""
    return pd.DataFrame({
        "period_label": ["Q1"] * 3 + ["Q2"] * 2, "period_start": pd.to_datetime(["2026-01-01"] * 3 + ["2026-04-01"] * 2),
        "alert_key": ["a", "b", "c", "a", "b"], "frequency_count": [2.0, 8.0, 0.0, 5.0, 5.0],
        "high": [0.0] * 5, "low": [2.0, 8.0, 0.0, 5.0, 5.0], "total_alerts": [2.0, 8.0, 0.0, 5.0, 5.0],
        "mean_mtta_minutes": [3.0, None, None, 4.0, 6.0], "mean_mttr_minutes": [100.0, 40.0, 10.0, 50.0, 70.0]})


def test_coverage_matches_hand_computed_values() -> None:
    cov = mtta_coverage(_panel()).set_index("period")
    q1 = cov.loc["Q1"]
    assert (q1["alert_rows"], q1["rows_missing_mtta"]) == (2, 1)  # the zero-count row is not an alert that fired
    assert q1["share_alerts_missing"] == pytest.approx(0.8) and q1["share_alerts_with_mtta"] == pytest.approx(0.2)
    assert q1["mttr_with_mtta"] == pytest.approx(100.0) and q1["mttr_without_mtta"] == pytest.approx(40.0)
    q2 = cov.loc["Q2"]
    assert q2["share_alerts_missing"] == 0 and pd.isna(q2["mttr_without_mtta"])


def test_warning_only_for_low_coverage_periods() -> None:
    dq = DataQuality()
    rows = pd.DataFrame(columns=["period_label", "alert_key"])
    check_panel(_panel(), rows, rows, dq)
    found = [f for f in dq.findings if f.check == "MTTA coverage"]
    assert len(found) == 1 and "Q1" in found[0].message and "80.0%" in found[0].message and found[0].level == "warning"


def test_notes_explain_partial_coverage_and_spread() -> None:
    notes = " ".join(coverage_notes(mtta_coverage(_panel())))
    assert "not counted as 0" in notes and "Q1" in notes and "80 percentage points" in notes and "lower weighted MTTR" in notes
    assert "nan" not in notes.casefold()
