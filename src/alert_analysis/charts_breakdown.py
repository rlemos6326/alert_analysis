"""Latest-period charts for Sheet 2 (section 11, charts 8 and 9). HIGH and LOW always use the same two colors."""

from pathlib import Path

import numpy as np
import pandas as pd

from alert_analysis.viz import (
    BLUE, COMPACT, HIGH_COLOR, INK_2, INTEGER, LOW_COLOR, MUTED, SURFACE, Charts, finish, new_figure, plural, truncate,
)

BINS = np.linspace(0, 1, 11)


def severity_bars(severity: pd.DataFrame, top_n: int, label: str, path: Path) -> str:
    """Chart 8: stacked HIGH and LOW for the top N alerts by total."""
    top = severity.head(top_n)
    fig, ax = new_figure(len(top))
    y = np.arange(len(top))[::-1]
    high, low = top["high"].to_numpy(), top["low"].to_numpy()
    ax.barh(y, high, height=0.6, color=HIGH_COLOR, label="HIGH")
    ax.barh(y, low, left=high, height=0.6, color=LOW_COLOR, edgecolor=SURFACE, linewidth=2, label="LOW")
    for yi, h, total in zip(y, high, high + low):
        mixed = f" ({h / total:.0%} HIGH)" if 0 < h < total else ""
        ax.text(total * 1.01, yi, f"{total:,.0f}{mixed}", va="center", fontsize=8, color=INK_2)
    ax.set_yticks(y, [truncate(t) for t in top["alert_description"]])
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    ax.set_xlim(0, (high + low).max() * 1.25)
    ax.xaxis.set_major_formatter(COMPACT)
    ax.set_xlabel("alerts in the period (Alert Breakdown sheet)")
    ax.legend(loc="lower right", fontsize=8)
    all_high, all_total = severity["high"].sum(), severity["total_alerts"].sum()
    title = f"HIGH is {all_high / all_total:.0%} of alerts; the top {len(top)} alerts by total raise " \
            f"{high.sum() / all_high:.0%} of all HIGH" if all_high else f"No HIGH alerts in {label}"
    finish(fig, ax, title, f"{label} · {len(severity)} alerts · {all_total:,.0f} alerts, top {len(top)} by total", path)
    return title


def high_share_histogram(severity: pd.DataFrame, label: str, path: Path) -> str:
    """Chart 9: distribution of HIGH share across alerts; low-sample alerts hatched."""
    fig, ax = new_figure(width=8)
    fig.set_figheight(4.2)
    enough, _ = np.histogram(severity.loc[~severity["low_sample"], "high_share"], bins=BINS)
    few, _ = np.histogram(severity.loc[severity["low_sample"], "high_share"], bins=BINS)
    left, width = BINS[:-1] + 0.005, 0.09
    ax.bar(left, enough, width=width, align="edge", color=BLUE, label="alerts")
    shown = few > 0
    ax.bar(left[shown], few[shown], bottom=enough[shown], width=width, align="edge", color=SURFACE,
           edgecolor=MUTED, linewidth=1, hatch="////", label="low sample")
    ax.yaxis.set_major_locator(INTEGER)
    ax.set_xticks(BINS, [f"{b:.0%}" for b in BINS])
    ax.set_xlabel("HIGH share of an alert's occurrences")
    ax.set_ylabel("number of alerts")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper center", fontsize=8)
    mix = severity["severity_mix"].value_counts()
    title = f"{plural(int(mix.get('mixed', 0)), 'alert')} mix HIGH and LOW; {mix.get('high_only', 0)} are HIGH only, " \
            f"{mix.get('low_only', 0)} LOW only"
    finish(fig, ax, title, f"{label} · {len(severity)} alerts · {plural(int(severity['mixed_flag'].sum()), 'mixed alert')} flagged "
           "(minority severity at or above the configured share)", path)
    return title


def draw_breakdown_charts(severity: pd.DataFrame, top_n: int, label: str, out: Path) -> Charts:
    """Draw charts 8 and 9, or skip them with a reason when the breakdown sheet has no alerts."""
    charts = Charts()
    jobs = {"08_high_low_top": lambda p: severity_bars(severity, top_n, label, p),
            "09_high_share_histogram": lambda p: high_share_histogram(severity, label, p)}
    for name, draw in jobs.items():
        if severity.empty:
            charts.skipped[name] = f"no Alert Breakdown rows in {label}"
            continue
        path = out / f"{name}.png"
        charts.drawn[name] = (path, draw(path))
    return charts
