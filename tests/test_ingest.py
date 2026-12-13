"""Ingestion, layout tolerance and data-quality findings (sections 4, 5, 19.2, 19.4)."""

import shutil
from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from conftest import load, periods_of, synthetic_config
from openpyxl import load_workbook

from alert_analysis.errors import ToolError
from alert_analysis.synthetic import PREFIX, VARIANTS, write_dataset

ALL_PERIODS = ["Q1_2025", "Q2_2025", "Q3_2025", "Q4_2025", "Q1_2026", "Q2_2026", "July_2026", "September_2026"]


def _key(n: int, panel: pd.DataFrame) -> str:
    return next(k for k in panel["alert_key"].unique() if k.startswith(f"synthetic alert {n:03d}"))


def _row(panel: pd.DataFrame, n: int, period: str) -> pd.Series:
    return panel[(panel["alert_key"] == _key(n, panel)) & (panel["period_label"] == period)].iloc[0]


def _findings(ctx, check: str) -> list:
    return [f for f in ctx.dq.findings if f.check == check]


def _edit(path: Path, sheet_index: int, cell: str, value: object) -> None:
    wb = load_workbook(path)
    wb.worksheets[sheet_index][cell] = value
    wb.save(path)


@pytest.mark.parametrize("variant", sorted(set(VARIANTS) - {"base"}))
def test_variant_panel_matches_base(variant: str, base_ctx, tmp_path: Path) -> None:
    ctx = load(write_dataset(tmp_path / "data", variant), synthetic_config(variant))
    pd.testing.assert_frame_equal(ctx.panel, base_ctx.panel)


def test_panel_shape_and_periods(base_ctx) -> None:
    panel = base_ctx.panel
    assert periods_of(panel) == ALL_PERIODS
    assert panel["alert_key"].nunique() == 36
    assert len(panel) == 36 * 8
    assert not panel.duplicated(["period_label", "alert_key"]).any()


def test_totals_row_and_header_offset_handled(base_ctx) -> None:
    table = base_ctx.result.tables["Q1_2025"]["frequency"]
    assert table.header_row == 4 and table.counts["summary_rows"] == 1
    assert not table.data["alert_description"].str.casefold().str.startswith("total").any()


def test_absent_alert_has_zero_count_and_nan_times(base_ctx) -> None:
    new = _row(base_ctx.panel, 5, "Q1_2025")
    assert new["frequency_count"] == 0 and new["high"] == 0
    assert np.isnan(new["mean_mtta_minutes"]) and np.isnan(new["mean_mttr_minutes"])
    assert _row(base_ctx.panel, 6, "September_2026")["frequency_count"] == 0


def test_duplicate_rows_combined_with_weighted_means(base_ctx) -> None:
    rows = base_ctx.freq_rows
    dup = rows[(rows["period_label"] == "Q2_2026") & rows["alert_key"].str.startswith("synthetic alert 009")]
    assert len(dup) == 2
    expected = (dup["frequency_count"] * dup["mean_mtta_minutes"]).sum() / dup["frequency_count"].sum()
    combined = _row(base_ctx.panel, 9, "Q2_2026")
    assert combined["frequency_count"] == dup["frequency_count"].sum()
    assert combined["mean_mtta_minutes"] == pytest.approx(expected)
    assert _findings(base_ctx, "duplicate rows")


def test_alias_merges_renamed_alert(base_ctx) -> None:
    keys = [k for k in base_ctx.panel["alert_key"].unique() if k.startswith("synthetic alert 007")]
    assert keys == ["synthetic alert 007 replication lag renamed"]
    assert (base_ctx.panel.loc[base_ctx.panel["alert_key"] == keys[0], "frequency_count"] > 0).all()


def test_alias_suggestions_without_aliases(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    (folder / "aliases.csv").unlink()
    ctx = load(folder, synthetic_config())
    pairs = ctx.dq.tables["alias_suggestions"]
    assert ((pairs["alert_key_a"] == "synthetic alert 007 replication lag")
            & (pairs["alert_key_b"] == "synthetic alert 007 replication lag renamed")).any()
    assert ctx.panel["alert_key"].nunique() == 37


def test_derived_columns(base_ctx) -> None:
    r = _row(base_ctx.panel, 1, "July_2026")
    assert r["count_per_30d"] == pytest.approx(r["frequency_count"] * 30 / 31)
    assert r["mean_ttr_total_minutes"] == pytest.approx(r["mean_mttr_minutes"])
    assert r["burden_total_min"] == pytest.approx(r["frequency_count"] * r["mean_ttr_total_minutes"])
    assert r["high_share"] == 1.0


def test_period_total_difference_reported(base_ctx) -> None:
    totals = base_ctx.dq.tables["period_totals"].set_index("period_label")
    july = totals.loc["July_2026"]
    assert july["period_total"] == base_ctx.panel.query("period_label == 'July_2026'")["frequency_count"].sum()
    assert july["difference"] == 3
    (finding,) = _findings(base_ctx, "period totals")
    assert f"{july['period_total']:g}" in finding.message and f"{july['breakdown_total']:g}" in finding.message
    assert finding.alerts == [_key(10, base_ctx.panel)]
    assert (totals.drop(index="July_2026")["difference"] == 0).all()


def test_gap_reported(base_ctx) -> None:
    assert base_ctx.result.gaps == [(pd.Timestamp("2026-08-01").date(), pd.Timestamp("2026-08-31").date())]
    assert _findings(base_ctx, "gaps")


def test_overlap_keeps_every_file(tmp_path: Path) -> None:
    ctx = load(write_dataset(tmp_path / "data", overlap=True), synthetic_config())
    assert periods_of(ctx.panel) == ALL_PERIODS[:4] + ["Q1_2026", "March_2026"] + ALL_PERIODS[5:]
    in_series = ctx.panel.drop_duplicates("period_label").set_index("period_label")["in_series"]
    assert in_series["Q1_2026"] and not in_series["March_2026"]
    assert [p.label for p, _ in ctx.result.outside_series] == ["March_2026"]
    assert [str(start) for start, _ in ctx.result.gaps] == ["2026-08-01"]
    assert _findings(ctx, "overlap")


def test_ignored_files_counted(tmp_path: Path) -> None:
    ctx = load(write_dataset(tmp_path / "data", "filenames"), synthetic_config())
    assert ctx.result.ignored_files == {"lock_files": 1, "other_files": 1, "side_files": 3}
    assert _findings(ctx, "file names")


def test_bad_values_coerced_and_negative_dropped(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    path = folder / f"{PREFIX}_Q1_2025.xlsx"
    _edit(path, 0, "C5", "not a number")
    _edit(path, 0, "B6", -4)
    ctx = load(folder, synthetic_config())
    table = ctx.result.tables["Q1_2025"]["frequency"]
    assert table.column_stats["mean_mtta_minutes"]["failed"] == 1
    assert table.counts["negative_rows"] == 1
    messages = [f.message for f in _findings(ctx, "rows dropped or coerced")]
    assert any("cell C5" in m for m in messages) and any("row 6 excluded" in m for m in messages)


def test_uncached_formulas_warned(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    _edit(folder / f"{PREFIX}_Q1_2025.xlsx", 1, "D5", "=B5+C5")
    ctx = load(folder, synthetic_config())
    assert ctx.result.tables["Q1_2025"]["breakdown"].uncached_formulas == ["D5"]
    assert _findings(ctx, "uncached formulas")


def test_missing_sheet_warns_and_keeps_going(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data", "split_workbooks")
    (folder / f"{PREFIX}_Q1_2025_breakdown.xlsx").unlink()
    ctx = load(folder, synthetic_config())
    assert _findings(ctx, "missing sheet")
    q1 = ctx.panel[ctx.panel["period_label"] == "Q1_2025"]
    assert q1["total_alerts"].isna().all() and q1["frequency_count"].sum() > 0


def _assert_three_part(error: ToolError, config_key: str) -> None:
    text = str(error)
    assert "Expected:" in text and "Found:" in text and "Fix:" in text
    assert config_key in error.fix


def test_error_missing_column(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    _edit(folder / f"{PREFIX}_Q1_2025.xlsx", 0, "C4", "something else")
    with pytest.raises(ToolError) as info:
        load(folder, synthetic_config())
    _assert_three_part(info.value, "column_aliases")
    assert "mean_mtta_minutes" in info.value.found


def test_error_no_matching_sheet(base_dir: Path) -> None:
    with pytest.raises(ToolError) as info:
        load(base_dir, synthetic_config(sheet_names={"frequency": "Nope", "breakdown": "Nope either"}))
    _assert_three_part(info.value, "sheet_names")


def test_error_unparseable_period(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    shutil.copy(folder / f"{PREFIX}_Q1_2025.xlsx", folder / f"{PREFIX}_Q9_2026.xlsx")
    with pytest.raises(ToolError) as info:
        load(folder, synthetic_config())
    _assert_three_part(info.value, "periods.csv")


def test_periods_csv_fallback(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    shutil.move(folder / f"{PREFIX}_July_2026.xlsx", folder / f"{PREFIX}_Q9_2026.xlsx")
    (folder / "periods.csv").write_text(
        f"file,period_label,start_date,end_date,granularity\n{PREFIX}_Q9_2026.xlsx,July_2026,2026-07-01,2026-07-31,month\n")
    assert "July_2026" in periods_of(load(folder, synthetic_config()).panel)


def test_error_two_files_same_period(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    shutil.copy(folder / f"{PREFIX}_Q1_2025.xlsx", folder / f"{PREFIX}_Q1_2025 (1).xlsx")
    with pytest.raises(ToolError) as info:
        load(folder, synthetic_config())
    assert f"{PREFIX}_Q1_2025.xlsx" in info.value.found and f"{PREFIX}_Q1_2025 (1).xlsx" in info.value.found


def test_error_excel_durations(tmp_path: Path) -> None:
    folder = write_dataset(tmp_path / "data")
    _edit(folder / f"{PREFIX}_Q1_2025.xlsx", 0, "D5", time(1, 30))
    with pytest.raises(ToolError) as info:
        load(folder, synthetic_config())
    _assert_three_part(info.value, "duration_unit")
    assert "D5" in info.value.found


def test_duration_unit_seconds(base_ctx, base_dir: Path) -> None:
    ctx = load(base_dir, synthetic_config(duration_unit="seconds"))
    ratio = ctx.panel["mean_mtta_minutes"] / base_ctx.panel["mean_mtta_minutes"]
    assert ratio.dropna().round(12).eq(round(1 / 60, 12)).all()
