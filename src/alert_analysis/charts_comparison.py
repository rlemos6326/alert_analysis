"""Charts for the two-period comparison dashboard. Orange = worse, blue = better, as in the other change charts."""

from pathlib import Path

import numpy as np
import pandas as pd

from alert_analysis.charts_movement import movers_chart, rate_mix_chart, waterfall_chart
from alert_analysis.viz import BLUE, COMPACT, HIGH_COLOR, INK_2, LOW_COLOR, ORANGE, Charts, finish, plt


def _kpi_values(kpis: pd.DataFrame, key: str) -> tuple[float, float]:
    row = kpis.set_index("kpi").loc[key]
    return float(row["before"]), float(row["after"])


def totals_chart(kpis: pd.DataFrame, before: str, after: str, path: Path) -> str:
    """Stacked HIGH and LOW alerts per 30 days, weighted MTTR and weighted MTTA (separate scales), for the two periods."""
    fig, (left, middle, right) = plt.subplots(1, 3, figsize=(12, 4.4))
    x = np.arange(2)
    high, low = _kpi_values(kpis, "high_per_30d"), _kpi_values(kpis, "low_per_30d")
    left.bar(x, high, width=0.5, color=HIGH_COLOR, label="HIGH")
    left.bar(x, low, width=0.5, bottom=high, color=LOW_COLOR, label="LOW")
    for xi, h, lo in zip(x, high, low):
        left.text(xi, h + lo, f"{h + lo:,.0f}", ha="center", va="bottom", fontsize=8, color=INK_2)
    left.yaxis.set_major_formatter(COMPACT)
    left.legend(fontsize=8, loc="upper center", ncol=2)
    # MTTA is usually far smaller than MTTR, so it gets its own axis instead of a sliver on top of the MTTR bar.
    for ax, values, color, ylabel in ((middle, _kpi_values(kpis, "weighted_mttr_minutes"), BLUE, "weighted MTTR, minutes"),
                                      (right, _kpi_values(kpis, "weighted_mtta_minutes"), ORANGE, "weighted MTTA, minutes")):
        ax.bar(x, np.nan_to_num(values), width=0.5, color=color)
        for xi, value in zip(x, values):
            ax.text(xi, 0 if np.isnan(value) else value, f"{value:,.1f}", ha="center", va="bottom", fontsize=8, color=INK_2)
        ax.set_ylabel(ylabel)
    left.set_ylabel("alerts per 30 days")
    for ax in (left, middle, right):
        ax.set_xticks(x, [before, after])
        ax.set_ylim(0, ax.get_ylim()[1] * 1.15)
        ax.grid(axis="x", visible=False)
    e2e = kpis.set_index("kpi").loc["alerts_per_30d"]
    title = f"Alerts per 30 days: {e2e['before']:,.0f} in {before}, {e2e['after']:,.0f} in {after}"
    finish(fig, left, title, "HIGH and LOW volume · weighted MTTR (includes MTTA) · weighted MTTA on its own scale, as it is much smaller", path)
    return title


def draw_comparison_charts(tables: dict[str, pd.DataFrame], before: str, after: str, out: Path) -> Charts:
    """Draw every dashboard chart that has data; record why any is skipped."""
    charts = Charts()
    drawn = {
        "c1_totals": lambda p: totals_chart(tables["kpis"], before, after, p),
        "c2_count_waterfall": lambda p: waterfall_chart(tables["count_decomposition"], p),
        "c3_rate_mix": lambda p: rate_mix_chart(tables["time_decomposition"], p),
    }
    if len(tables["wins"]) + len(tables["regressions"]):
        drawn["c4_movers"] = lambda p: movers_chart(tables["wins"], tables["regressions"], p)
    else:
        charts.skipped["c4_movers"] = "no alert changed enough to count as a win or regression"
    for name, draw in drawn.items():
        path = out / f"{name}.png"
        charts.drawn[name] = (path, draw(path))
    return charts
