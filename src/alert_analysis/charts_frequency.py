"""Latest-period charts for Sheet 1 (section 11, charts 1 to 7). Titles state the finding from computed tables."""

from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.axes import Axes

from alert_analysis.metrics import alerts_to_reach, pareto
from alert_analysis.viz import BLUE, COMPACT, Charts, INK, INK_2, MUTED, ORANGE, SURFACE, finish, hbars, new_figure, plain_log, truncate

SCATTER_LABELS = 5
SCATTER_LABEL_CHARS = 32


def _subtitle(label: str, n: int, what: str) -> str:
    return f"{label} · {n} alerts · {what}"


def pareto_chart(alerts: pd.DataFrame, label: str, levels: list[float], path: Path) -> str:
    """Chart 1: cumulative share of alert volume with the Pareto levels marked."""
    table = pareto(alerts, "frequency_count")
    fig, ax = new_figure(width=8)
    ranks, cum = table["rank"].to_numpy(), table["cum_share"].to_numpy() * 100
    ax.plot(ranks, cum, color=BLUE)
    for level in levels:
        n = alerts_to_reach(table, level)
        ax.plot([n], [cum[n - 1]], "o", color=BLUE, markersize=8, markeredgecolor=SURFACE, markeredgewidth=2)
        ax.annotate(f"{n} alerts reach {level:.0%}", (n, cum[n - 1]), xytext=(8, -14),
                    textcoords="offset points", fontsize=8, color=INK_2)
    ax.set_ylim(0, 103)
    ax.set_xlim(0.5, max(len(table), 2) + 0.5)
    ax.set_xlabel("alerts ranked by count (most frequent first)")
    ax.set_ylabel("cumulative share of alert volume (%)")
    top_level = max(levels)
    title = f"{alerts_to_reach(table, top_level)} of {len(table)} alerts cause {top_level:.0%} of alert volume"
    finish(fig, ax, title, _subtitle(label, len(table), f"{alerts['frequency_count'].sum():,.0f} alerts fired"), path)
    return title


def frequency_chart(top: pd.DataFrame, label: str, n_alerts: int, path: Path) -> str:
    """Chart 2: top N alerts by count."""
    fig, ax = new_figure(len(top))
    hbars(ax, top["alert_description"].tolist(), top["frequency_count"].tolist(), hatched=top["low_sample"].tolist())
    ax.set_xlabel("alerts fired in the period")
    title = f"Top {len(top)} alerts are {top['share'].sum():.0%} of alert volume"
    finish(fig, ax, title, _subtitle(label, n_alerts, "count per alert"), path)
    return title


def time_chart(top: pd.DataFrame, column: str, weighted: float, what: str, label: str, n_alerts: int, path: Path) -> str:
    """Charts 3 and 4: top N alerts by mean MTTA or MTTR, with the weighted value as a reference line."""
    fig, ax = new_figure(len(top))
    hbars(ax, top["alert_description"].tolist(), top[column].tolist(), color=ORANGE if "mtta" in column else BLUE,
          fmt="{:,.0f} min")
    ax.axvline(weighted, color=MUTED, linewidth=1)
    ax.text(weighted, len(top) - 0.4, f" weighted {what}: {weighted:,.0f} min", fontsize=8, color=INK_2, va="bottom")
    ax.set_xlabel(f"mean time to {'acknowledge' if 'mtta' in column else 'repair'} (minutes)")
    worst = top.iloc[0][column]
    title = f"Slowest alert to {'acknowledge' if 'mtta' in column else 'repair'}: {worst:,.0f} min, " \
            f"{worst / weighted:.1f}x the weighted {what}"
    finish(fig, ax, title, _subtitle(label, n_alerts, f"alerts with at least the minimum count; mean per alert"), path)
    return title


def burden_chart(top: pd.DataFrame, total_burden: float, label: str, n_alerts: int, path: Path) -> str:
    """Chart 5: end-to-end burden of the top N, split into acknowledge and repair parts."""
    fig, ax = new_figure(len(top))
    y = np.arange(len(top))[::-1]
    mtta = top["burden_mtta_min"].to_numpy(dtype=float) / 60
    mttr = top["burden_mttr_min"].to_numpy(dtype=float) / 60
    # The bar is the MTTR burden. If MTTA exceeds MTTR (inconsistent source data) the whole bar is shown as MTTA
    # and the label is starred. Missing MTTA/MTTR stays unknown in the data; here it just draws no bar part.
    inconsistent = mtta > mttr
    ack = np.nan_to_num(np.minimum(mtta, mttr), nan=0.0)
    rep = np.nan_to_num(np.clip(mttr - mtta, 0, None), nan=0.0)
    ax.barh(y, ack, height=0.6, color=ORANGE, label="waiting for acknowledgement (MTTA)")
    ax.barh(y, rep, left=ack, height=0.6, color=BLUE, edgecolor=SURFACE, linewidth=2, label="repair (MTTR minus MTTA)")
    for yi, total, flag in zip(y, ack + rep, inconsistent):
        ax.text(total * 1.01, yi, f"{total:,.0f} h{' *' if flag else ''}", va="center", fontsize=8, color=INK_2)
    ax.set_yticks(y, [truncate(t) for t in top["alert_description"]])
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    ax.set_xlim(0, max((ack + rep).max() * 1.12, 1.0))
    ax.xaxis.set_major_formatter(COMPACT)
    ax.set_xlabel("end-to-end burden (alert-hours = count x MTTR)")
    ax.legend(loc="lower right", fontsize=8)
    share = top["burden_total_min"].sum() / total_burden
    title = f"Top {len(top)} alerts carry {share:.0%} of end-to-end alert time"
    note = "MTTR (includes acknowledgement) summed over all occurrences"
    if inconsistent.any():
        note += "; * MTTA is above MTTR in the source, check the data"
    finish(fig, ax, title, _subtitle(label, n_alerts, note), path)
    return title


def _number_points(ax: Axes, df: pd.DataFrame, x: str, y: str) -> str:
    """Number the top-burden points on the chart; return the key text for the footer."""
    top = df.nlargest(SCATTER_LABELS, "burden_total_min")
    for n, row in enumerate(top.itertuples(), start=1):
        ax.annotate(str(n), (getattr(row, x), getattr(row, y)), xytext=(7, 5), textcoords="offset points",
                    fontsize=8, fontweight="bold", color=INK, ha="left", va="bottom")
    keys = [f"{n}  {truncate(d)}" for n, d in enumerate(top["alert_description"], start=1)]
    return "Numbered: highest end-to-end burden\n" + "\n".join(keys)


def _low_sample_points(ax: Axes, alerts: pd.DataFrame, x: str, y: str) -> None:
    low = alerts[alerts["low_sample"]].dropna(subset=[x, y])
    if len(low):
        ax.scatter(low[x], low[y], s=30, facecolors="none", edgecolors=MUTED, linewidths=1, label="low sample (not classified)")


def quadrant_chart(classified: pd.DataFrame, alerts: pd.DataFrame, cuts: dict, label: str, path: Path) -> str:
    """Chart 6: frequency vs MTTR, bubble size = burden, quadrant lines at the cut values."""
    fig, ax = new_figure(width=8.5)
    fig.set_figheight(5.5)
    size = 30 + 400 * classified["burden_total_min"] / classified["burden_total_min"].max()
    top = classified["quadrant"] == "Frequent and slow"
    for mask, color, name in ((~top, BLUE, "other quadrants"), (top, ORANGE, "frequent and slow (top priority)")):
        ax.scatter(classified.loc[mask, "frequency_count"], classified.loc[mask, "mean_mttr_minutes"], s=size[mask],
                   color=color, alpha=0.75, edgecolors=SURFACE, linewidths=2, label=name)
    _low_sample_points(ax, alerts, "frequency_count", "mean_mttr_minutes")
    ax.axvline(cuts["frequency_count"], color=MUTED, linewidth=1)
    ax.axhline(cuts["mean_mttr_minutes"], color=MUTED, linewidth=1)
    plain_log(ax, "x")
    plain_log(ax, "y")
    for (xa, ya, text) in ((0.99, 0.99, "Frequent and slow"), (0.99, 0.01, "Frequent and fast"),
                           (0.01, 0.99, "Rare and slow"), (0.01, 0.01, "Rare and fast")):
        ax.text(xa, ya, text, transform=ax.transAxes, ha="right" if xa > 0.5 else "left",
                va="top" if ya > 0.5 else "bottom", fontsize=8, color=MUTED)
    key = _number_points(ax, classified, "frequency_count", "mean_mttr_minutes")
    ax.set_xlabel("alerts fired in the period (log scale)")
    ax.set_ylabel("mean time to repair, MTTR (minutes, log scale)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=3, fontsize=8)
    title = f"{int(top.sum())} of {len(classified)} alerts are frequent and slow: the top priority"
    finish(fig, ax, title, _subtitle(label, len(classified), "bubble size = end-to-end burden; lines at the cut values"),
           path, footer=key)
    return title


def response_chart(classified: pd.DataFrame, alerts: pd.DataFrame, cuts: dict, label: str, path: Path) -> str:
    """Chart 7: MTTA vs MTTR with median lines and response-profile corners."""
    fig, ax = new_figure(width=8.5)
    fig.set_figheight(5.5)
    waiting = classified["ack_share"] > 0.5
    for mask, color, name in ((~waiting, BLUE, "repair takes longer"), (waiting, ORANGE, "acknowledgement takes longer")):
        if not mask.any():
            continue
        ax.scatter(classified.loc[mask, "mean_mtta_minutes"], classified.loc[mask, "mean_mttr_minutes"], s=60,
                   color=color, edgecolors=SURFACE, linewidths=2, label=name)
    _low_sample_points(ax, alerts, "mean_mtta_minutes", "mean_mttr_minutes")
    ax.axvline(cuts["mean_mtta_minutes"], color=MUTED, linewidth=1)
    ax.axhline(cuts["mean_mttr_minutes"], color=MUTED, linewidth=1)
    plain_log(ax, "x")
    plain_log(ax, "y")
    for (xa, ya, text) in ((0.99, 0.01, "High MTTA, low MTTR: routing, paging, ownership"),
                           (0.01, 0.99, "Low MTTA, high MTTR: runbooks, tooling"),
                           (0.99, 0.99, "Both high")):
        ax.text(xa, ya, text, transform=ax.transAxes, ha="right" if xa > 0.5 else "left",
                va="top" if ya > 0.5 else "bottom", fontsize=8, color=MUTED)
    key = _number_points(ax, classified, "mean_mtta_minutes", "mean_mttr_minutes")
    ax.set_xlabel("mean time to acknowledge, MTTA (minutes, log scale)")
    ax.set_ylabel("mean time to repair, MTTR (minutes, log scale)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.14), ncol=3, fontsize=8)
    median_share = classified["ack_share"].median()
    if waiting.sum() * 2 > len(classified):
        title = f"{int(waiting.sum())} of {len(classified)} alerts spend longer waiting for acknowledgement than in repair"
    else:
        count = "all" if waiting.sum() == 0 else f"{int((~waiting).sum())} of"
        title = f"Repair dominates for {count} {len(classified)} alerts; " \
                f"acknowledgement is {median_share:.0%} of the median alert's time"
    finish(fig, ax, title, _subtitle(label, len(classified), "lines at the median MTTA and MTTR"), path, footer=key)
    return title


def draw_frequency_charts(tables: dict[str, pd.DataFrame], cuts: dict, kpis: pd.Series, label: str,
                          levels: list[float], out: Path) -> Charts:
    """Draw charts 1 to 7 for one period; skip (with a reason) any chart without enough data."""
    charts = Charts()
    alerts, classified, n = tables["alerts"], tables["classification"], len(tables["alerts"])
    jobs = {
        "01_pareto_counts": (n >= 2, lambda p: pareto_chart(alerts, label, levels, p)),
        "02_top_frequency": (n >= 1, lambda p: frequency_chart(tables["rank_frequency"], label, n, p)),
        "03_top_mtta": (len(tables["rank_mtta_mean"]) >= 1, lambda p: time_chart(
            tables["rank_mtta_mean"], "mean_mtta_minutes", kpis["weighted_mtta_minutes"], "MTTA", label, n, p)),
        "04_top_mttr": (len(tables["rank_mttr_mean"]) >= 1, lambda p: time_chart(
            tables["rank_mttr_mean"], "mean_mttr_minutes", kpis["weighted_mttr_minutes"], "MTTR", label, n, p)),
        "05_burden_split": (len(tables["rank_e2e_burden"]) >= 1, lambda p: burden_chart(
            tables["rank_e2e_burden"], alerts["burden_total_min"].sum(), label, n, p)),
        "06_frequency_vs_mttr": (len(classified) >= 4, lambda p: quadrant_chart(classified, alerts, cuts, label, p)),
        "07_mtta_vs_mttr": (len(classified) >= 4, lambda p: response_chart(classified, alerts, cuts, label, p)),
    }
    for name, (possible, draw) in jobs.items():
        if not possible:
            charts.skipped[name] = "not enough alerts with the minimum count in the latest period"
            continue
        path = out / f"{name}.png"
        charts.drawn[name] = (path, draw(path))
    return charts
