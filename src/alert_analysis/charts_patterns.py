"""Charts for the per-quarter pattern analysis: correlation heatmap, count vs. MTTR, Pareto, and the shift between periods."""

from pathlib import Path

import numpy as np
import pandas as pd

from alert_analysis.patterns import MIN_ABS_RHO, VARIABLES, bubble_key
from alert_analysis.viz import BLUE, COMPACT, HIGH_COLOR, INK_2, LOW_COLOR, ORANGE, SURFACE, finish, plain_log, plt, truncate

SHORT = {"frequency_count": "count", "mean_mtta_minutes": "MTTA", "mean_mttr_minutes": "MTTR",
         "repair_minutes": "repair", "high_share": "HIGH share"}


def correlation_chart(corr: pd.DataFrame, label: str, path: Path) -> str:
    """Heatmap of Spearman rho; cells tied by definition are greyed and marked 'def'."""
    names = list(VARIABLES)
    grid = np.full((len(names), len(names)), np.nan)
    marks = [["" for _ in names] for _ in names]
    for _, r in corr.iterrows():
        i, j = names.index(r["var_x"]), names.index(r["var_y"])
        grid[i, j] = grid[j, i] = r["rho"]
        text = "def" if r["by_definition"] else ("n/a" if pd.isna(r["rho"]) else f"{r['rho']:+.2f}")
        marks[i][j] = marks[j][i] = text
    fig, ax = plt.subplots(figsize=(6.4, 5.6))
    shown_masked = np.ma.masked_invalid(grid)
    for i, j in np.argwhere(np.array(marks, dtype=object) == "def"):
        shown_masked[i, j] = np.ma.masked
    ax.set_facecolor("#e1e0d9")
    image = ax.imshow(shown_masked, cmap="RdBu_r", vmin=-1, vmax=1)
    for i in range(len(names)):
        for j in range(len(names)):
            text = "" if i == j else marks[i][j]
            ax.text(j, i, text, ha="center", va="center", fontsize=9, color=INK_2)
    ax.set_xticks(range(len(names)), [SHORT[n] for n in names], rotation=30, ha="right")
    ax.set_yticks(range(len(names)), [SHORT[n] for n in names])
    ax.grid(False)
    fig.colorbar(image, ax=ax, shrink=0.8, label="Spearman rho")
    strong = corr[corr["pattern"]]
    title = (f"{label}: {len(strong)} correlation{'s' if len(strong) != 1 else ''} stand out across alerts"
             if len(strong) else f"{label}: no correlation between count, times and severity stands out")
    n = int(corr["n_alerts"].max())
    finish(fig, ax, title, f"Spearman rank correlation over {n} alerts · 'def' = linked by definition (MTTR includes MTTA)",
           path, footer=f"A pattern needs |rho| >= {MIN_ABS_RHO} and p < 0.05. Correlation is not cause.")
    return title


KEY_ROWS = 45  # most legend rows that fit beside the chart; the full key is in patterns.md and patterns.xlsx


def scatter_chart(frame: pd.DataFrame, label: str, min_count: int, path: Path) -> str:
    """Count vs. MTTR per alert; numbered bubbles sized by burden, red = mostly HIGH, purple = mostly LOW, with a key."""
    key = bubble_key(frame, min_count)
    rows = min(len(key), KEY_ROWS)
    fig = plt.figure(figsize=(13, max(6.0, 2.4 + 0.21 * rows)))
    grid = fig.add_gridspec(1, 2, width_ratios=[3, 1.6])
    ax, legend = fig.add_subplot(grid[0]), fig.add_subplot(grid[1])
    if len(key):
        size = 120 + 700 * key["burden_mttr_min"] / key["burden_mttr_min"].max()
        color = np.where(key["high_share"].fillna(0) >= 0.5, HIGH_COLOR, LOW_COLOR)
        ax.scatter(key["frequency_count"], key["mean_mttr_minutes"], s=size, c=color, alpha=0.6, edgecolors=SURFACE)
        for _, r in key.iterrows():
            ax.text(r["frequency_count"], r["mean_mttr_minutes"], str(r["bubble"]), ha="center", va="center",
                    fontsize=6.5, fontweight="bold", color="#0b0b0b")
        plain_log(ax, "x")
        plain_log(ax, "y")
        ax.axvline(key["frequency_count"].median(), color=INK_2, lw=0.8, ls="--")
        ax.axhline(key["mean_mttr_minutes"].median(), color=INK_2, lw=0.8, ls="--")
    ax.set_xlabel("alerts in the period (log scale)")
    ax.set_ylabel("MTTR, minutes (log scale)")
    legend.axis("off")
    legend.set_xlim(0, 1)
    legend.set_ylim(0, rows + 2)
    legend.text(0, rows + 1, f"{'#':<4s}{'alert':<34s}{'count':>5s}{'MTTR':>7s}", fontsize=7.5, fontweight="bold",
                family="monospace", va="center", color=INK_2)
    for i, r in key.head(rows).iterrows():
        legend.text(0, rows - i, f"{r['bubble']:<3d} {truncate(r['alert_description'], 32):<34s}{r['frequency_count']:>5,.0f}"
                    f"{r['mean_mttr_minutes']:>7,.0f}", fontsize=7, family="monospace", va="center", color=INK_2)
    note = "" if len(key) <= KEY_ROWS else f"\nKey shows the {KEY_ROWS} largest of {len(key)} alerts; the full key is in patterns.md."
    title = f"{label}: alert count against MTTR for each alert"
    finish(fig, ax, title, "top right = frequent and slow to resolve · each bubble is numbered, the key is on the right",
           path, footer=f"Bubble size = count x MTTR · red = mostly HIGH, purple = mostly LOW · dashed = medians · MTTR in minutes\n"
                        f"Alerts with fewer than {min_count} occurrences or no MTTR are left out.{note}")
    return title


def quadrant_chart(combined: pd.DataFrame, quad: pd.DataFrame, cut_count: float, cut_mttr: float, periods: list[str],
                   min_count: int, path: Path) -> str:
    """All alerts over the periods combined in grey; the frequent-and-slow ones numbered and sized by burden, with a key."""
    eligible = combined[(combined["frequency_count"] >= min_count) & (combined["mean_mttr_minutes"] > 0)]
    rows = min(len(quad), KEY_ROWS)
    fig = plt.figure(figsize=(13, max(6.0, 2.4 + 0.21 * rows)))
    grid = fig.add_gridspec(1, 2, width_ratios=[3, 1.6])
    ax, legend = fig.add_subplot(grid[0]), fig.add_subplot(grid[1])
    ax.scatter(eligible["frequency_count"], eligible["mean_mttr_minutes"], s=30, c="#c3c2b7", alpha=0.8, edgecolors=SURFACE)
    if len(quad):
        size = 120 + 700 * quad["burden_mttr_min"] / quad["burden_mttr_min"].max()
        color = np.where(quad["high_share"].fillna(0) >= 0.5, HIGH_COLOR, LOW_COLOR)
        ax.scatter(quad["frequency_count"], quad["mean_mttr_minutes"], s=size, c=color, alpha=0.6, edgecolors=SURFACE)
        for _, r in quad.iterrows():
            ax.text(r["frequency_count"], r["mean_mttr_minutes"], str(r["rank"]), ha="center", va="center",
                    fontsize=6.5, fontweight="bold", color="#0b0b0b")
    plain_log(ax, "x")
    plain_log(ax, "y")
    ax.axvline(cut_count, color=INK_2, lw=0.8, ls="--")
    ax.axhline(cut_mttr, color=INK_2, lw=0.8, ls="--")
    ax.set_xlabel(f"alerts in {' + '.join(periods)} (log scale)")
    ax.set_ylabel("MTTR, minutes (log scale, count-weighted)")
    legend.axis("off")
    legend.set_xlim(0, 1)
    legend.set_ylim(0, rows + 2)
    legend.text(0, rows + 1, f"{'#':<4s}{'alert':<34s}{'count':>5s}{'MTTR':>7s}", fontsize=7.5, fontweight="bold",
                family="monospace", va="center", color=INK_2)
    for i, r in quad.head(rows).iterrows():
        legend.text(0, rows - i, f"{r['rank']:<3d} {truncate(r['alert_description'], 32):<34s}{r['frequency_count']:>5,.0f}"
                    f"{r['mean_mttr_minutes']:>7,.0f}", fontsize=7, family="monospace", va="center", color=INK_2)
    note = "" if len(quad) <= KEY_ROWS else f"\nKey shows the {KEY_ROWS} largest of {len(quad)} alerts; the full list is in combined_upper_right.md."
    title = f"{len(quad)} alerts are both frequent and slow to resolve {'across' if len(periods) > 1 else 'in'} {' and '.join(periods)}"
    finish(fig, ax, title, "numbered bubbles = above the median count and the median MTTR · grey = all other alerts",
           path, footer=f"Bubble size = count x MTTR · red = mostly HIGH, purple = mostly LOW · dashed = medians "
                        f"({cut_count:,.0f} alerts, {cut_mttr:,.0f} min) · MTTR in minutes\n"
                        f"Counts summed over the periods. Alerts with fewer than {min_count} occurrences or no MTTR are left out.{note}")
    return title


def pareto_chart(frame: pd.DataFrame, label: str, top: int, path: Path) -> str:
    """Counts of the top alerts with the cumulative share of all alerts."""
    counts = frame.sort_values(["frequency_count", "alert_key"], ascending=[False, True], kind="stable")
    cum = counts["frequency_count"].cumsum() / counts["frequency_count"].sum()
    shown = counts.head(top)
    fig, ax = plt.subplots(figsize=(8.6, 5.2))
    x = np.arange(len(shown))
    ax.bar(x, shown["frequency_count"], color=BLUE, width=0.7)
    ax.set_xticks(x, [truncate(t, 18) for t in shown["alert_description"]], rotation=45, ha="right", fontsize=7)
    ax.yaxis.set_major_formatter(COMPACT)
    ax.set_ylabel("alerts in the period")
    twin = ax.twinx()
    twin.plot(x, cum.head(top).to_numpy(), color=ORANGE, marker="o", ms=3)
    twin.set_ylim(0, 1.05)
    twin.set_ylabel("cumulative share of all alerts")
    twin.grid(False)
    twin.spines["right"].set_visible(True)
    title = f"{label}: the top {len(shown)} alerts make up {cum.iloc[len(shown) - 1]:.0%} of all alerts"
    finish(fig, ax, title, "bars = alert count · line = cumulative share", path)
    return title


def shift_chart(shifts: pd.DataFrame, first: str, second: str, path: Path) -> str:
    """Spearman rho of each non-definitional pair in both periods."""
    pairs = [f"{SHORT[x]} vs {SHORT[y]}" for x, y in zip(shifts["var_x"], shifts["var_y"])]
    y = np.arange(len(pairs))[::-1]
    fig, ax = plt.subplots(figsize=(8, max(3.6, 1.6 + 0.5 * len(pairs))))
    ax.barh(y + 0.19, shifts["rho_a"].fillna(0), height=0.36, color=BLUE, label=first)
    ax.barh(y - 0.19, shifts["rho_b"].fillna(0), height=0.36, color=ORANGE, label=second)
    ax.set_yticks(y, pairs)
    ax.axvline(0, color=INK_2, lw=0.8)
    ax.set_xlim(-1, 1)
    ax.set_xlabel("Spearman rho")
    ax.grid(axis="y", visible=False)
    ax.legend(fontsize=8, loc="lower right")
    moved = int(shifts["shifted"].sum())
    title = (f"{moved} relationship{'s' if moved != 1 else ''} shifted noticeably from {first} to {second}"
             if moved else f"Relationships between alerts held steady from {first} to {second}")
    finish(fig, ax, title, "correlation across alerts in each period · pairs tied by definition are left out", path)
    return title


def trend_chart(trend: pd.DataFrame, periods: list[str], path: Path) -> str:
    """Spearman rho of each non-definitional pair across all periods; pairs that moved are drawn bold."""
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    x = np.arange(len(periods))
    for _, row in trend.iterrows():
        values = [row[f"rho_{label}"] for label in periods]
        ax.plot(x, values, marker="o", lw=2.4 if row["moved"] else 1.0, alpha=1 if row["moved"] else 0.45,
                color=ORANGE if row["moved"] else INK_2, label=f"{SHORT[row['var_x']]} vs {SHORT[row['var_y']]}" if row["moved"] else None)
    ax.axhline(0, color=INK_2, lw=0.8)
    ax.set_xticks(x, periods)
    ax.set_ylim(-1, 1)
    ax.set_ylabel("Spearman rho")
    if trend["moved"].any():
        ax.legend(fontsize=8, loc="lower left", ncol=2)
    moved = int(trend["moved"].sum())
    title = (f"{moved} relationship{'s' if moved != 1 else ''} moved noticeably across {periods[0]} to {periods[-1]}"
             if moved else f"Relationships between alerts held steady across {periods[0]} to {periods[-1]}")
    finish(fig, ax, title, "correlation across alerts in each period · pairs tied by definition are left out", path)
    return title
