"""Cross-period charts over the trend series (section 11, charts 10 to 13 and 17).

Periods sit on a date axis. Bars span their period; lines use circle markers for months, squares for quarters,
and break across gaps. Counts are always per 30 days.
"""

from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap, LogNorm

from alert_analysis.viz import (
    AQUA, BLUE, COMPACT, GRID, HIGH_COLOR, INK, INK_2, LOW_COLOR, MUTED, ORANGE, SURFACE, finish, truncate,
)

MARKERS = {"month": "o", "quarter": "s"}
SEQUENTIAL = LinearSegmentedColormap.from_list(
    "blue_ramp", ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"])


def gap_line(ax: Axes, periods: pd.DataFrame, values: np.ndarray, color: str, label: str | None = None, size: float = 6) -> None:
    """Line through period midpoints, broken across gaps, markers by granularity."""
    mid = periods["period_start"] + (periods["period_end"] - periods["period_start"]) / 2
    gap_after = (periods["period_start"].shift(-1) - periods["period_end"]).dt.days.fillna(1).to_numpy() > 1
    xs, ys = [], []
    for x, y, gap in zip(mid, values, gap_after):
        xs.append(x)
        ys.append(y)
        if gap:
            xs.append(x + pd.Timedelta(days=1))
            ys.append(np.nan)
    ax.plot(xs, ys, color=color, label=label)
    for grain, marker in MARKERS.items():
        mask = (periods["granularity"] == grain).to_numpy()
        ax.plot(mid[mask], np.asarray(values)[mask], marker, color=color, markersize=size,
                markeredgecolor=SURFACE, markeredgewidth=1.5, linestyle="none")


def label_periods(ax: Axes, periods: pd.DataFrame, size: float = 7.5) -> None:
    """Name each period (for example Q1_2026, July_2026) under its midpoint instead of showing dates."""
    mid = periods["period_start"] + (periods["period_end"] - periods["period_start"]) / 2
    ax.set_xticks(mdates.date2num(mid.dt.to_pydatetime()))
    ax.set_xticklabels(periods["period_label"].tolist(), rotation=35, ha="right", fontsize=size)


def mark_interventions(ax: Axes, interventions: pd.DataFrame | None, key: str | None = None, label: bool = True) -> None:
    """Numbered vertical lines at intervention dates (all of them, or those for `key` and for ALL)."""
    if interventions is None or interventions.empty:
        return
    for n, row in enumerate(interventions.to_dict("records"), start=1):
        if key is None or row["alert_key"] in (key, "all"):
            ax.axvline(row["date"], color=INK_2, linewidth=1)
            if label:
                ax.annotate(str(n), (row["date"], 1), xycoords=("data", "axes fraction"), xytext=(3, -10),
                            textcoords="offset points", fontsize=8, fontweight="bold", color=INK)


def intervention_key(interventions: pd.DataFrame | None) -> str:
    """Footer text listing the numbered interventions."""
    if interventions is None or interventions.empty:
        return ""
    lines = [f"{n}  {row['date']:%Y-%m-%d}  {truncate(str(row['action']), 60)} ({'all alerts' if row['alert_key'] == 'all' else 'one alert'})"
             for n, row in enumerate(interventions.to_dict("records"), start=1)]
    return "Interventions\n" + "\n".join(lines)


def period_bars(ax: Axes, periods: pd.DataFrame, parts: list[tuple[np.ndarray, str, str]]) -> None:
    """Stacked bars spanning each period's dates; parts = [(values, color, label)]."""
    bottom = np.zeros(len(periods))
    for values, color, label in parts:
        ax.bar(periods["period_start"], values, width=periods["days"] - 3, bottom=bottom, align="edge",
               color=color, edgecolor=SURFACE, linewidth=1.5, label=label)
        bottom = bottom + np.nan_to_num(values)


def _span(periods: pd.DataFrame) -> str:
    return f"{periods['period_label'].iloc[0]} to {periods['period_label'].iloc[-1]} · {len(periods)} periods"


def kpi_chart(wide: pd.DataFrame, changes: pd.DataFrame, path: Path, interventions: pd.DataFrame | None = None) -> str:
    """Chart 10: alerts per 30 days (HIGH and LOW stacked) and weighted MTTA plus (MTTR minus MTTA) stacked."""
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(9, 6.4), sharex=True)
    period_bars(top, wide, [(wide["high_per_30d"].to_numpy(), HIGH_COLOR, "HIGH"), (wide["low_per_30d"].to_numpy(), LOW_COLOR, "LOW")])
    top.set_ylabel("alerts per 30 days")
    top.yaxis.set_major_formatter(COMPACT)
    top.legend(loc="upper left", ncol=2, fontsize=8)
    period_bars(bottom, wide, [(wide["weighted_mtta_minutes"].to_numpy(), ORANGE, "MTTA (acknowledge)"),
                               (np.clip(wide["weighted_mttr_minutes"].to_numpy() - wide["weighted_mtta_minutes"].to_numpy(), 0, None),
                                BLUE, "repair (MTTR minus MTTA)")])
    bottom.set_ylabel("weighted minutes (stack = MTTR)")
    bottom.legend(loc="upper left", ncol=2, fontsize=8)
    for ax in (top, bottom):
        ax.grid(axis="x", visible=False)
        mark_interventions(ax, interventions, label=ax is top)
    label_periods(bottom, wide)
    latest = changes[changes["period_label"] == wide["period_label"].iloc[-1]].set_index("kpi")
    alerts, e2e = latest.loc["alerts_per_30d"], latest.loc["weighted_e2e_minutes"]
    title = (f"Since {alerts['baseline_period']}: alerts per 30 days {alerts['baseline_pct']:+.0%} ({alerts['baseline_status']}), "
             f"end-to-end time {e2e['baseline_pct']:+.0%} ({e2e['baseline_status']})")
    finish(fig, top, title, _span(wide) + " · bars span each period; gaps are missing data", path,
           footer=intervention_key(interventions))
    return title


def heatmap_chart(series: pd.DataFrame, periods: pd.DataFrame, path: Path, top: int = 20) -> str:
    """Chart 11: top alerts by period, color = alerts per 30 days (log scale)."""
    order = series.groupby("alert_key")["count_per_30d"].sum().sort_values(ascending=False, kind="stable").head(top).index
    grid = series.pivot(index="alert_key", columns="period_label", values="count_per_30d").loc[order, periods["period_label"]]
    names = series.drop_duplicates("alert_key", keep="last").set_index("alert_key").loc[order, "alert_description"]
    fig, ax = plt.subplots(figsize=(9, 1.6 + 0.3 * len(order)))
    values = grid.to_numpy(dtype="float64")
    positive = values[values > 0]
    shown = np.ma.masked_where(~(values > 0), values)
    image = ax.imshow(shown, aspect="auto", cmap=SEQUENTIAL, norm=LogNorm(vmin=positive.min(), vmax=positive.max()))
    ax.set_facecolor(GRID)
    ax.set_xticks(range(len(grid.columns)), grid.columns, rotation=30, ha="right")
    ax.set_yticks(range(len(order)), [truncate(n) for n in names])
    ax.grid(visible=False)
    ax.tick_params(length=0)
    bar = fig.colorbar(image, ax=ax, fraction=0.03, pad=0.02)
    bar.set_label("alerts per 30 days (log scale)", color=INK_2)
    bar.outline.set_visible(False)
    every = int((values > 0).all(axis=1).sum())
    title = f"{every} of the top {len(order)} alerts fired in every period"
    finish(fig, ax, title, _span(periods) + " · grey cells: the alert did not fire", path)
    return title


def small_multiples_chart(series: pd.DataFrame, periods: pd.DataFrame, keys: list[str], trends: pd.DataFrame, path: Path,
                          interventions: pd.DataFrame | None = None) -> str:
    """Chart 12: count per 30 days, MTTA and MTTR for the top alerts by burden, one row per alert."""
    metrics = [("count_per_30d", "alerts / 30 days", BLUE), ("mean_mtta_minutes", "MTTA (min)", ORANGE),
               ("mean_mttr_minutes", "MTTR (min)", BLUE)]
    fig, axes = plt.subplots(len(keys), 3, figsize=(10, 0.9 + 1.25 * len(keys)), sharex=True, squeeze=False)
    for row, key in enumerate(keys):
        data = series[series["alert_key"] == key].set_index("period_label").loc[periods["period_label"]]
        for col, (metric, name, color) in enumerate(metrics):
            ax = axes[row, col]
            gap_line(ax, periods, data[metric].to_numpy(dtype="float64"), color, size=4)
            ax.set_ylim(bottom=0)
            ax.yaxis.set_major_formatter(COMPACT)
            ax.tick_params(labelsize=7)
            ax.grid(axis="x", visible=False)
            mark_interventions(ax, interventions, key=key, label=False)
            if row == 0:
                ax.set_title(name, fontsize=9, color=INK_2, loc="left")
        axes[row, 0].set_ylabel(truncate(data["alert_description"].iloc[-1], 28), fontsize=7.5, rotation=0,
                                ha="right", va="center", color=INK)
    for ax in axes[-1]:
        label_periods(ax, periods, size=6.5)
    counts = trends[(trends["metric"] == "count_per_30d") & trends["alert_key"].isin(keys)]["trend"]
    title = (f"Top {len(keys)} alerts by burden: count trend rising for {int((counts == 'rising').sum())}, "
             f"falling for {int((counts == 'falling').sum())}")
    finish(fig, axes[0, 0], title, _span(periods) + " · circles = months, squares = quarters; gaps break the line; "
           "vertical lines = interventions", path)
    return title


def bump_chart(series: pd.DataFrame, periods: pd.DataFrame, top: int, path: Path) -> str:
    """Chart 13: rank by alerts per 30 days for the latest top N; the latest top 3 highlighted, others recessive."""
    ranked = series.sort_values(["period_label", "count_per_30d", "alert_key"], ascending=[True, False, True], kind="stable")
    ranked["rank"] = (ranked.groupby("period_label").cumcount() + 1).astype("float64")
    ranked.loc[ranked["frequency_count"] == 0, "rank"] = np.nan
    latest = periods["period_label"].iloc[-1]
    keys = ranked[ranked["period_label"] == latest].nsmallest(top, "rank")["alert_key"].tolist()
    fig, ax = plt.subplots(figsize=(9, 5.2))
    last_mid = periods["period_start"].iloc[-1] + (periods["period_end"].iloc[-1] - periods["period_start"].iloc[-1]) / 2
    highlight = [BLUE, ORANGE, AQUA]
    for position in reversed(range(len(keys))):
        data = ranked[ranked["alert_key"] == keys[position]].set_index("period_label").loc[periods["period_label"]]
        color = highlight[position] if position < len(highlight) else GRID
        gap_line(ax, periods, data["rank"].to_numpy(dtype="float64"), color, size=5)
        ax.annotate(f"{position + 1}. {truncate(data['alert_description'].iloc[-1], 30)}", (last_mid, position + 1),
                    xytext=(10, 0), textcoords="offset points", va="center", fontsize=7.5,
                    color=INK if position < len(highlight) else INK_2, annotation_clip=False)
    ax.set_ylim(top + 0.5, 0.5)
    ax.set_yticks(range(1, top + 1))
    ax.set_ylabel("rank by alerts per 30 days (1 = most)")
    ax.grid(axis="x", visible=False)
    label_periods(ax, periods)
    first = ranked[(ranked["alert_key"] == keys[0]) & (ranked["rank"] == 1)]["period_label"].nunique()
    title = f"The current #1 alert has ranked first in {first} of {len(periods)} periods"
    fig.subplots_adjust(right=0.72)
    finish(fig, ax, title, _span(periods) + f" · top {len(keys)} in {latest}; top 3 highlighted", path)
    return title


def severity_share_chart(wide: pd.DataFrame, trend: str, path: Path) -> str:
    """Chart 17: HIGH share over time."""
    fig, ax = plt.subplots(figsize=(9, 4))
    share = wide["high_share"].to_numpy(dtype="float64") * 100
    gap_line(ax, wide, share, HIGH_COLOR)
    ax.set_ylim(0, max(100, np.nanmax(share) * 1.1))
    ax.set_ylabel("HIGH share of alerts (%)")
    ax.grid(axis="x", visible=False)
    label_periods(ax, wide)
    title = f"HIGH share went from {share[0]:.0f}% to {share[-1]:.0f}% ({trend})"
    finish(fig, ax, title, _span(wide) + " · circles = months, squares = quarters", path)
    return title


def forecast_chart(wide: pd.DataFrame, forecast: pd.Series, path: Path) -> str:
    """Chart 19: alerts per 30 days with the indicative next-period forecast and its interval."""
    fig, ax = plt.subplots(figsize=(9, 4))
    gap_line(ax, wide, wide["alerts_per_30d"].to_numpy(dtype="float64"), BLUE, label="actual")
    last = wide.iloc[-1]
    x_next = last["period_end"] + pd.Timedelta(days=int(last["days"]) / 2)
    ax.errorbar([x_next], [forecast["forecast"]], yerr=[[forecast["forecast"] - forecast["low"]], [forecast["high"] - forecast["forecast"]]],
                fmt="D", color=ORANGE, ecolor=ORANGE, elinewidth=2, capsize=6, markersize=7, label="indicative forecast")
    ax.set_ylim(0, max(wide["alerts_per_30d"].max(), forecast["high"]) * 1.15)
    ax.set_ylabel("alerts per 30 days")
    ax.yaxis.set_major_formatter(COMPACT)
    ax.grid(axis="x", visible=False)
    ax.legend(loc="lower left", fontsize=8)
    title = (f"Next period, indicative: {forecast['forecast']:,.0f} alerts per 30 days "
             f"({forecast['low']:,.0f} to {forecast['high']:,.0f}), {forecast['method']} method")
    finish(fig, ax, title, _span(wide) + " · interval = +/- 1.96 x rolling-origin RMSE; not a plan", path)
    return title
