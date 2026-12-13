"""Interventions before/after (section 8.6)."""

from pathlib import Path

import pandas as pd
import pytest
from conftest import synthetic_config

from alert_analysis.clean import read_aliases
from alert_analysis.errors import ToolError
from alert_analysis.interventions import before_after, read_interventions
from alert_analysis.pipeline import Context, run_pipeline
from alert_analysis.quality import DataQuality
from alert_analysis.synthetic import write_dataset

KEY = "synthetic alert 002 memory pressure"


def _plan(folder: Path, body: str, panel: pd.DataFrame) -> tuple[pd.DataFrame, DataQuality]:
    (folder / "interventions.csv").write_text("date,alert_description,action,owner\n" + body, encoding="utf-8")
    dq = DataQuality()
    return read_interventions(folder, read_aliases(folder), panel, dq), dq


def test_before_after_by_hand(base_ctx, tmp_path: Path) -> None:
    plan, _ = _plan(tmp_path, "2025-07-01,Synthetic alert 002 memory pressure,tuned,team\n", base_ctx.panel)
    row = before_after(base_ctx.panel, plan).iloc[0]
    rows = base_ctx.panel[(base_ctx.panel["alert_key"] == KEY)].set_index("period_label")
    before = rows.loc[["Q1_2025", "Q2_2025"]]
    assert row["periods_before"] == 2 and row["periods_after"] == 6
    assert row["per_30d_before"] == pytest.approx(before["frequency_count"].sum() * 30 / before["days"].sum())
    weights = before["frequency_count"]
    assert row["mttr_before"] == pytest.approx((weights * before["mean_mttr_minutes"]).sum() / weights.sum())
    assert row["per_30d_change"] < 0


def test_straddling_period_left_out(base_ctx, tmp_path: Path) -> None:
    plan, _ = _plan(tmp_path, "2025-08-15,ALL,policy,team\n", base_ctx.panel)
    row = before_after(base_ctx.panel, plan).iloc[0]
    assert (row["alert_key"], row["periods_before"], row["periods_after"]) == ("all", 2, 5)


def test_unknown_alert_and_bad_date_warn(base_ctx, tmp_path: Path) -> None:
    plan, dq = _plan(tmp_path, "2025-07-01,No such alert,x,y\nnot a date,ALL,x,y\n2026-01-01,ALL,x,y\n", base_ctx.panel)
    assert plan["alert_key"].tolist() == ["all"]
    messages = [f.message for f in dq.findings if f.check == "interventions"]
    assert any("rows [3]" in m and "no readable date" in m for m in messages)
    assert any("rows [2]" in m and "not found" in m for m in messages)
    assert all("No such alert" not in m for m in messages)


def test_missing_columns_is_three_part(base_ctx, tmp_path: Path) -> None:
    (tmp_path / "interventions.csv").write_text("when,what\n2025-01-01,x\n", encoding="utf-8")
    with pytest.raises(ToolError) as info:
        read_interventions(tmp_path, read_aliases(tmp_path), base_ctx.panel, DataQuality())
    assert "interventions.csv" in info.value.fix and "missing columns" in info.value.found


def test_no_file_gives_a_note(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    (folder / "interventions.csv").unlink()
    ctx = run_pipeline(Context([folder], tmp_path / "out", synthetic_config()))
    assert ctx.tables["interventions"].empty
    assert "No interventions.csv" in (tmp_path / "out" / "summary.md").read_text(encoding="utf-8")
