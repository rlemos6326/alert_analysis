"""Change charts (section 11, charts 14, 15, 16 and 18) and the cross-period chart driver.

Worse (more alerts, more time) is orange and better is blue, always with a legend or label saying so.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from alert_analysis.charts_trends import (
    bump_chart, gap_line, heatmap_chart, kpi_chart, label_periods, severity_share_chart, small_multiples_chart,
)
from alert_analysis.trends import ALERT_METRICS, series_panel
from alert_analysis.viz import (
    AQUA, BLUE, COMPACT, INK, INK_2, MUTED, ORANGE, SURFACE, Charts, finish, new_figure, plural, truncate,
)

MOVERS = 8
ANOMALY_PANELS = 4


def waterfall_chart(parts: pd.DataFrame, path: Path) -> str:
    """Chart 14: start, new, disappeared, increases, decreases, end in alerts per 30 days."""
    values = parts.set_index("component")["alerts_per_30d"]
    fig, ax = new_figure(width=8.5)
    fig.set_figheight(4.4)
    running = values["start"]
    for i, (name, value) in enumerate(values.items()):
        if name in ("start", "end"):
            bottom, height, color = 0, value, MUTED
        else:
            bottom, height, color = (running, value, ORANGE if value > 0 else BLUE)
            running += value
        ax.bar(i, height, bottom=bottom, width=0.6, color=color, edgecolor=SURFACE)
        ax.text(i, max(bottom, bottom + height), f"{value:+,.0f}" if name not in ("start", "end") else f"{value:,.0f}",
                ha="center", va="bottom", fontsize=8, color=INK_2)
    ax.set_xticks(range(len(values)), [n.replace(" alerts", "\nalerts") for n in values.index])
    ax.set_ylabel("alerts per 30 days")
    ax.yaxis.set_major_formatter(COMPACT)
    ax.grid(axis="x", visible=False)
    ax.set_ylim(min(0, values.drop(["start", "end"]).cumsum().add(values["start"]).min()) * 0.9, None)
    change = values["end"] - values["start"]
    drivers = values.drop(["start", "end"])
    driver = drivers.abs().idxmax()
    title = f"Alerts per 30 days {change:+,.0f} ({change / values['start']:+.0%}); largest driver: {driver} ({drivers[driver]:+,.0f})"
    first, last = parts["from_period"].iloc[0], parts["to_period"].iloc[0]
    finish(fig, ax, title, f"{first} to {last} · orange adds alerts, blue removes them", path)
    return title


def rate_mix_chart(times: pd.DataFrame, path: Path) -> str:
    """Chart 15: rate effect vs mix effect for weighted MTTA, MTTR and end-to-end time."""
    fig, ax = new_figure(width=8.5)
    fig.set_figheight(3.8)
    y = np.arange(len(times))[::-1]
    ax.barh(y + 0.17, times["rate"], height=0.32, color=BLUE, label="rate: the same alerts got faster or slower")
    ax.barh(y - 0.17, times["mix"], height=0.32, color=AQUA, label="mix: a shift in which alerts dominate")
    ax.plot(times["change"], y, "D", color=INK, markersize=6, label="total change")
    ax.axvline(0, color=MUTED, linewidth=1)
    ax.set_yticks(y, times["metric"])
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel("change in weighted minutes")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.25), ncol=3, fontsize=8)
    e2e = times.iloc[-1]
    title = (f"Weighted end-to-end time {e2e['change']:+.1f} min: {e2e['rate']:+.1f} from the same alerts (rate), "
             f"{e2e['mix']:+.1f} from the alert mix")
    finish(fig, ax, title, f"{e2e['from_period']} to {e2e['to_period']} · rate + mix = total change", path)
    return title


def anomaly_chart(panel: pd.DataFrame, flags: pd.DataFrame, config: dict, path: Path) -> str:
    """Chart 16: series with the flagged point and the median +/- k*MAD band of its prior history."""
    series = series_panel(panel)
    periods = series.drop_duplicates("period_label")[["period_label", "period_start", "period_end", "granularity", "days"]]
    shown = flags.head(ANOMALY_PANELS)
    fig, axes = plt.subplots(1, len(shown), figsize=(3.1 * len(shown) + 1, 3.6), squeeze=False)
    width = config["robust_z_threshold"] / 0.6745
    for ax, row in zip(axes[0], shown.itertuples()):
        data = series[series["alert_key"] == row.alert_key].set_index("period_label").loc[periods["period_label"]]
        gap_line(ax, periods.reset_index(drop=True), data[row.metric].to_numpy(dtype="float64"), BLUE, size=4)
        flagged = periods.set_index("period_label").loc[row.period_label]
        mid = flagged["period_start"] + (flagged["period_end"] - flagged["period_start"]) / 2
        ax.axhspan(row.history_median - width * row.mad, row.history_median + width * row.mad, color=BLUE, alpha=0.1,
                   label="normal range from prior periods")
        ax.plot([mid], [row.value], "o", markersize=11, markerfacecolor="none", markeredgecolor=ORANGE, markeredgewidth=2.5)
        ax.set_title(f"{truncate(row.alert_description, 30)}\n{ALERT_METRICS[row.metric]}", fontsize=8, color=INK, loc="left")
        ax.set_ylim(bottom=0)
        ax.tick_params(labelsize=7)
        ax.grid(axis="x", visible=False)
        label_periods(ax, periods.reset_index(drop=True), size=6.5)
    title = f"{plural(len(flags), 'point')} flagged as unusual against their own history"
    finish(fig, axes[0, 0], title, "orange ring = flagged period; shaded band = median +/- the robust z threshold "
           "of prior periods; ranked by burden", path)
    return title


def movers_chart(wins: pd.DataFrame, regressions: pd.DataFrame, path: Path) -> str:
    """Chart 18: diverging bars of the change in burden (alert-hours per 30 days) for wins and regressions."""
    rows = pd.concat([regressions.head(MOVERS), wins.head(MOVERS)]).dropna(subset=["impact_burden_per_30d"])
    rows = rows.drop_duplicates("alert_key").sort_values("impact_burden_per_30d", kind="stable")
    fig, ax = new_figure(len(rows), width=9)
    hours = rows["impact_burden_per_30d"].to_numpy() / 60
    y = np.arange(len(rows))
    ax.barh(y, hours, height=0.6, color=np.where(hours > 0, ORANGE, BLUE))
    for yi, h, status, time_status in zip(y, hours, rows["status"], rows["time_status"]):
        reason = status if time_status in ("Stable", "Insufficient data") else f"count {status}, time {time_status}"
        ax.text(h, yi, f" {h:+,.0f} h ({reason}) ", va="center", ha="left" if h > 0 else "right", fontsize=7.5, color=INK_2)
    ax.axvline(0, color=MUTED, linewidth=1)
    ax.set_yticks(y, [truncate(t) for t in rows["alert_description" if "alert_description" in rows else "alert_key"]])
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    limit = np.abs(hours).max() * 1.5
    ax.set_xlim(-limit, limit)
    ax.set_xlabel("change in end-to-end burden (alert-hours per 30 days); blue = win, orange = regression")
    first, last = (wins if len(wins) else regressions)[["from_period", "to_period"]].iloc[0]
    title = f"{plural(len(wins), 'win')} and {plural(len(regressions), 'regression')} from {first} to {last}"
    finish(fig, ax, title, f"largest {MOVERS} of each by change in burden", path)
    return title


def draw_cross_period_charts(tables: dict[str, pd.DataFrame], panel: pd.DataFrame, config: dict, out: Path) -> Charts:
    """Draw charts 10 to 18, skipping (with a reason) any the data cannot support."""
    charts = Charts()
    wide = tables.get("scoreboard")
    if wide is None:
        for name in ("10_kpi_trends", "11_heatmap", "12_small_multiples", "13_rank_bump", "14_count_waterfall",
                     "15_rate_vs_mix", "16_anomalies", "17_severity_share", "18_wins_regressions"):
            charts.skipped[name] = "needs at least 2 periods in the trend series"
        return charts
    series = series_panel(panel)
    periods = wide[["period_label", "period_start", "period_end", "granularity", "days"]]
    latest = series[series["period_label"] == periods["period_label"].iloc[-1]]
    top6 = latest.nlargest(6, "burden_total_min")["alert_key"].tolist()
    share_trend = tables["portfolio_trends"]
    severity_ok = wide["high_share"].notna().all()
    with_desc = {name: tables[name].merge(latest[["alert_key", "alert_description"]], on="alert_key", how="left")
                 for name in ("wins", "regressions")}
    jobs = {
        "10_kpi_trends": (severity_ok, "HIGH/LOW missing for some periods",
                          lambda p: kpi_chart(wide, tables["scoreboard_changes"], p, tables.get("interventions"))),
        "11_heatmap": (True, "", lambda p: heatmap_chart(series, periods, p)),
        "12_small_multiples": (len(top6) > 0, "no alerts in the latest period",
                               lambda p: small_multiples_chart(series, periods, top6, tables["alert_trends"], p,
                                                               tables.get("interventions"))),
        "13_rank_bump": (True, "", lambda p: bump_chart(series, periods, config["top_n"], p)),
        "14_count_waterfall": (True, "", lambda p: waterfall_chart(tables["count_decomposition"], p)),
        "15_rate_vs_mix": (True, "", lambda p: rate_mix_chart(tables["time_decomposition"], p)),
        "16_anomalies": (len(tables["anomalies"]) > 0, "no anomalies flagged",
                         lambda p: anomaly_chart(panel, tables["anomalies"], config, p)),
        "17_severity_share": (severity_ok, "HIGH/LOW missing for some periods",
                              lambda p: severity_share_chart(wide, _high_trend(share_trend), p)),
        "18_wins_regressions": (len(tables["wins"]) + len(tables["regressions"]) > 0, "no wins or regressions passed the guards",
                                lambda p: movers_chart(with_desc["wins"], with_desc["regressions"], p)),
    }
    for name, (possible, reason, draw) in jobs.items():
        if not possible:
            charts.skipped[name] = reason
            continue
        path = out / f"{name}.png"
        charts.drawn[name] = (path, draw(path))
    return charts


def _high_trend(portfolio: pd.DataFrame) -> str:
    row = portfolio.set_index("metric").loc["high_per_30d"]
    return f"HIGH per 30 days: {row['trend']}"
