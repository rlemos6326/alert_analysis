"""combine: three monthly workbooks become one quarterly workbook."""

from pathlib import Path

import pytest
import yaml
from openpyxl import Workbook, load_workbook

from conftest import synthetic_config

from alert_analysis.cli import main
from alert_analysis.combine import combine_months, write_quarter
from alert_analysis.errors import ToolError
from alert_analysis.synthetic import PREFIX

FREQ = "Alert Frequency & Response"
BRK = "Alert Breakdown"


def _month(folder: Path, month: str, freq: list, brk: list) -> Path:
    book = Workbook()
    book.active.title = FREQ
    book.active.append(["alert_description", "frequency_count", "mean_mtta_minutes", "mean_mttr_minutes"])
    for row in freq:
        book.active.append(row)
    sheet = book.create_sheet(BRK)
    sheet.append(["alert_description", "HIGH", "LOW", "Total Alerts"])
    for row in brk:
        sheet.append(row)
    path = folder / f"{PREFIX}_{month}_2026.xlsx"
    book.save(path)
    return path


def _three(folder: Path, months: tuple[str, ...] = ("July", "August", "September")) -> list[Path]:
    data = [([["a", 10, 10, 100], ["b", 5, 20, 50]], [["a", 4, 6, 10], ["b", 5, 0, 5]]),
            ([["a", 30, 20, 200]], [["a", 10, 20, 30]]),
            ([["a", 60, 30, 300], ["c", 1, 5, 5]], [["a", 60, 0, 60], ["c", 0, 1, 1]])]
    return [_month(folder, m, f, b) for m, (f, b) in zip(months, data)]


def test_combines_counts_and_weights_times(tmp_path: Path) -> None:
    paths = _three(tmp_path)
    quarter, tables, _ = combine_months(paths, synthetic_config())
    assert quarter.label == "Q3_2026"
    freq = tables["frequency"].set_index("alert_key")
    assert freq.loc["a", "frequency_count"] == 100
    assert freq.loc["a", "mean_mtta_minutes"] == pytest.approx((10 * 10 + 30 * 20 + 60 * 30) / 100)
    assert freq.loc["a", "mean_mttr_minutes"] == pytest.approx((10 * 100 + 30 * 200 + 60 * 300) / 100)
    assert freq.loc["b", "frequency_count"] == 5 and freq.loc["c", "frequency_count"] == 1
    brk = tables["breakdown"].set_index("alert_key")
    assert brk.loc["a", ["high", "low", "total_alerts"]].tolist() == [74, 26, 100]


def test_written_workbook_is_readable_and_inputs_untouched(tmp_path: Path) -> None:
    (tmp_path / "in").mkdir()
    paths = _three(tmp_path / "in")
    before = [p.read_bytes() for p in paths]
    out = tmp_path / "out"
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(synthetic_config()))
    assert main(["combine", "--input", *map(str, paths), "--out", str(out), "--config", str(config)]) == 0
    assert (out / f"{PREFIX}_Q3_2026.xlsx").exists()
    (out / f"{PREFIX}_Q3_2026.xlsx").unlink()
    quarter, tables, _ = combine_months(paths, synthetic_config())
    written = write_quarter(quarter, tables, synthetic_config(), out)
    assert written.name == f"{PREFIX}_Q3_2026.xlsx"
    book = load_workbook(written)
    assert book.sheetnames == [FREQ, BRK]
    assert [c.value for c in book[BRK][1]] == ["alert_description", "HIGH", "LOW", "Total Alerts"]
    assert [p.read_bytes() for p in paths] == before
    with pytest.raises(ToolError):
        write_quarter(quarter, tables, synthetic_config(), out)


def test_refuses_wrong_months(tmp_path: Path) -> None:
    with pytest.raises(ToolError):
        combine_months(_three(tmp_path, ("July", "August", "October")), synthetic_config())
    other = tmp_path / "two"
    other.mkdir()
    with pytest.raises(ToolError):
        combine_months(_three(other)[:2], synthetic_config())
    straddle = tmp_path / "straddle"
    straddle.mkdir()
    with pytest.raises(ToolError):
        combine_months(_three(straddle, ("August", "September", "October")), synthetic_config())
