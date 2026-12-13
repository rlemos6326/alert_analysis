"""Multi-period comparison dashboard (HTML, PDF, Excel) and its charts. Every number comes from the computed tables."""

from pathlib import Path

import numpy as np
import pandas as pd

from alert_analysis.charts_movement import movers_chart
from alert_analysis.compare import NOTABLE
from alert_analysis.coverage import DEFAULT_WARN_SHARE, coverage_blocks
from alert_analysis.compare_multi import PER_ALERT_METRICS, MultiComparison
from alert_analysis.dashboard import _change_text, fmt_value, to_html, write_pdf
from alert_analysis.excel import write_results
from alert_analysis.report_blocks import Block, hours, minutes, num, text
from alert_analysis.viz import BLUE, COMPACT, HIGH_COLOR, INK_2, LOW_COLOR, ORANGE, Charts, finish, new_figure, plt, plural, truncate


def _period_colors(n: int) -> list:
    """Light to dark blue in date order, so the latest period is the strongest."""
    return list(plt.cm.Blues(np.linspace(0.35, 0.9, n)))


def totals_chart(kpis: pd.DataFrame, labels: list[str], path: Path) -> str:
    """Stacked HIGH and LOW alerts per 30 days, weighted MTTR and weighted MTTA (separate scales), per period."""
    k = kpis.set_index("kpi")
    fig, (left, middle, right) = plt.subplots(1, 3, figsize=(12.5, 4.4))
    x = np.arange(len(labels))
    high, low = k.loc["high_per_30d", labels].to_numpy(float), k.loc["low_per_30d", labels].to_numpy(float)
    left.bar(x, high, width=0.55, color=HIGH_COLOR, label="HIGH")
    left.bar(x, low, width=0.55, bottom=high, color=LOW_COLOR, label="LOW")
    for xi, total in zip(x, high + low):
        left.text(xi, total, f"{total:,.0f}", ha="center", va="bottom", fontsize=8, color=INK_2)
    # MTTA is usually far smaller than MTTR, so it gets its own axis instead of a sliver on top of the MTTR bar.
    mtta, mttr = k.loc["weighted_mtta_minutes", labels].to_numpy(float), k.loc["weighted_mttr_minutes", labels].to_numpy(float)
    for ax, values, color, name in ((middle, mttr, BLUE, "MTTR (includes MTTA)"), (right, mtta, ORANGE, "MTTA")):
        ax.bar(x, np.nan_to_num(values), width=0.55, color=color, label=name)
        for xi, value in zip(x, values):
            ax.text(xi, 0 if np.isnan(value) else value, f"{value:,.1f}", ha="center", va="bottom", fontsize=8, color=INK_2)
    for ax, ylabel in ((left, "alerts per 30 days"), (middle, "weighted MTTR, minutes"), (right, "weighted MTTA, minutes")):
        ax.set_xticks(x, labels)
        ax.set_ylabel(ylabel)
        ax.set_ylim(0, ax.get_ylim()[1] * 1.15)
        ax.grid(axis="x", visible=False)
    left.legend(fontsize=8, loc="upper center", ncol=2)
    left.yaxis.set_major_formatter(COMPACT)
    alerts = k.loc["alerts_per_30d", labels]
    title = "Alerts per 30 days: " + ", ".join(f"{alerts[label]:,.0f} in {label}" for label in labels)
    finish(fig, left, title, "HIGH and LOW volume · weighted MTTR (includes MTTA) · weighted MTTA on its own scale, as it is much smaller", path)
    return title


def grouped_chart(top: pd.DataFrame, labels: list[str], metric: str, xlabel: str, path: Path) -> str:
    """One group of bars per top alert, one bar per period (light to dark = oldest to newest)."""
    n = len(top)
    fig, ax = new_figure(n * len(labels) // 2 + 2, width=9)
    height = 0.8 / len(labels)
    base = np.arange(n)[::-1].astype(float)
    for i, (label, color) in enumerate(zip(labels, _period_colors(len(labels)))):
        values = top[f"{metric}__{label}"].to_numpy(float)
        ax.barh(base + (len(labels) / 2 - i - 0.5) * height, np.nan_to_num(values), height=height, color=color, label=label)
    ax.set_yticks(base, [truncate(t) for t in top["alert_description"]])
    ax.xaxis.set_major_formatter(COMPACT)
    ax.set_xlabel(xlabel)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    ax.legend(fontsize=8, loc="lower right")
    first, last = np.nansum(top[f"{metric}__{labels[0]}"]), np.nansum(top[f"{metric}__{labels[-1]}"])
    what = "Alert rate" if metric == "count_per_30d" else "MTTR"
    title = f"{what} of the {n} biggest alerts, {labels[0]} to {labels[-1]}: {first:,.0f} to {last:,.0f} summed over the {n}"
    finish(fig, ax, title, f"top {n} alerts by burden in {labels[-1]} · one bar per period", path)
    return title


def draw_multi_charts(comp: MultiComparison, out: Path) -> Charts:
    """Draw every dashboard chart that has data; record why any is skipped."""
    charts, t, labels = Charts(), comp.tables, comp.labels
    jobs = {"m1_totals": lambda p: totals_chart(t["kpis"], labels, p)}
    if len(t["top_alerts"]):
        jobs["m2_top_alert_rates"] = lambda p: grouped_chart(t["top_alerts"], labels, "count_per_30d", "alerts per 30 days", p)
        jobs["m3_top_alert_mttr"] = lambda p: grouped_chart(t["top_alerts"], labels, "mean_mttr_minutes", "MTTR in minutes (includes MTTA)", p)
    else:
        charts.skipped["m2_top_alert_rates"] = charts.skipped["m3_top_alert_mttr"] = "no alerts with the minimum count"
    for i, (before, after) in enumerate(zip(labels, labels[1:]), start=1):
        wins, regs = (t[name][(t[name]["from_period"] == before) & (t[name]["to_period"] == after)]
                      for name in ("step_wins", "step_regressions"))
        name = f"m{3 + i}_movers_{before}_to_{after}"
        if len(wins) + len(regs):
            jobs[name] = lambda p, w=wins, r=regs: movers_chart(w, r, p)
        else:
            charts.skipped[name] = "no alert changed enough to count as a win or regression"
    for name, draw in jobs.items():
        path = out / f"{name}.png"
        charts.drawn[name] = (path, draw(path))
    return charts


def headline_bullets(comp: MultiComparison) -> list[str]:
    """Generated bullets: volume, HIGH, time, persistent risers and fallers, new and gone alerts."""
    t, labels = comp.tables, comp.labels
    k = t["kpis"].set_index("kpi")
    bullets = []
    for key, name in (("alerts_per_30d", "Alerts per 30 days"), ("high_per_30d", "HIGH alerts per 30 days")):
        row = k.loc[key]
        bullets.append(f"{name}: " + ", then ".join(f"{num(row[label])} in {label}" for label in labels) + f" ({_change_text(row)}).")
    e, a, r = k.loc["weighted_e2e_minutes"], k.loc["weighted_mtta_minutes"], k.loc["weighted_mttr_minutes"]
    bullets.append("Weighted end-to-end time (= MTTR, includes MTTA): " + ", then ".join(minutes(e[label]) for label in labels)
                   + f" ({_change_text(e)}); MTTA " + ", then ".join(minutes(a[label]) for label in labels)
                   + "; MTTR " + ", then ".join(minutes(r[label]) for label in labels) + ".")
    trends = t["persistent_trends"]
    rising, falling = int((trends["direction"] == "rising every period").sum()), int((trends["direction"] == "falling every period").sum())
    bullets.append(f"{plural(rising, 'alert')} rose in every period and {plural(falling, 'alert')} fell in every period "
                   f"({labels[0]} to {labels[-1]}).")
    bullets.append(f"{plural(len(t['new_in_last']), 'alert')} appear for the first time in {labels[-1]} and "
                   f"{plural(len(t['gone_by_last']), 'alert')} fired in {labels[0]} but not in {labels[-1]}.")
    return bullets


def _kpi_table(comp: MultiComparison) -> Block:
    k = comp.tables["kpis"]
    data = {"KPI": k["kpi_name"]}
    for label in comp.labels:
        data[label] = [fmt_value(kind, value) for kind, value in zip(k["kind"], k[label])]
    data["Change first to last"] = [_change_text(row) for _, row in k.iterrows()]
    return Block("table", pd.DataFrame(data))


def _per_alert(df: pd.DataFrame, labels: list[str], metrics: dict[str, str]) -> Block:
    out = pd.DataFrame({"Alert": df["alert_description"].map(text)})
    for metric, name in metrics.items():
        for label in labels:
            out[f"{name} {label}"] = df[f"{metric}__{label}"].map(lambda v: num(v, 1))
    return Block("table", out.reset_index(drop=True))


def _movers(df: pd.DataFrame) -> Block:
    rows = df.head(NOTABLE)
    out = pd.DataFrame({
        "Alert": rows["alert_description"].map(text),
        "Per 30 days before": rows["count_per_30d_0"].map(lambda v: num(v, 1)),
        "Per 30 days after": rows["count_per_30d_1"].map(lambda v: num(v, 1)),
        "End-to-end min before": rows["mean_ttr_total_minutes_0"].map(lambda v: num(v, 1)),
        "End-to-end min after": rows["mean_ttr_total_minutes_1"].map(lambda v: num(v, 1)),
        "Count / time": rows["status"] + " / " + rows["time_status"],
        "Burden change": rows["impact_burden_per_30d"].map(lambda v: hours(v, signed=True) + " per 30 d"),
    })
    return Block("table", out.reset_index(drop=True))


def _alert_list(df: pd.DataFrame) -> Block:
    return Block("table", pd.DataFrame({"Alert": df.head(NOTABLE * 2)["alert_description"].map(text)}).reset_index(drop=True))


def _step(df: pd.DataFrame, before: str, after: str) -> pd.DataFrame:
    return df[(df["from_period"] == before) & (df["to_period"] == after)]


def build_blocks(comp: MultiComparison, charts: Charts) -> list[Block]:
    """Dashboard content in reading order."""
    t, labels = comp.tables, comp.labels

    def chart(name: str) -> Block:
        return Block("chart", (name, charts.drawn[name][1])) if name in charts.drawn \
            else Block("note", f"Chart not drawn: {charts.skipped[name]}.")

    warn = comp.ctx.config.get("mtta_missing_warn_share", DEFAULT_WARN_SHARE)
    blocks = [Block("h2", "Headlines"), Block("headline", headline_bullets(comp)), _kpi_table(comp), chart("m1_totals"),
              *coverage_blocks(t["mtta_coverage"], warn),
              Block("h2", "The biggest alerts, period by period"), _per_alert(t["top_alerts"], labels, PER_ALERT_METRICS),
              chart("m2_top_alert_rates"), chart("m3_top_alert_mttr")]
    for i, (before, after) in enumerate(zip(labels, labels[1:]), start=1):
        blocks += [Block("h2", f"What changed: {before} to {after}"), chart(f"m{3 + i}_movers_{before}_to_{after}")]
        for name, title in (("step_regressions", "Biggest regressions"), ("step_wins", "Biggest wins")):
            rows = _step(t[name], before, after)
            if len(rows):
                blocks += [Block("h3", f"{title} (top {NOTABLE})"), _movers(rows)]
        for name, title in (("step_new", f"New in {after}"), ("step_resolved", f"No longer firing in {after}")):
            rows = _step(t[name], before, after)
            if len(rows):
                blocks += [Block("h3", f"{title} ({plural(len(rows), 'alert')})"), _alert_list(rows)]
    trends = t["persistent_trends"]
    if len(trends):
        table = pd.DataFrame({"Alert": trends["alert_description"].map(text), "Pattern": trends["direction"]})
        for label in labels:
            table[f"Per 30 days {label}"] = trends[f"count_per_30d__{label}"].map(lambda v: num(v, 1))
        table["Burden change"] = trends["burden_change_min"].map(lambda v: hours(v, signed=True))
        blocks += [Block("h2", "Alerts that moved the same way every period"), Block("table", table.head(10).reset_index(drop=True)),
                   Block("note", "Strictly rising or falling rate in every consecutive period, starting from at least the minimum "
                                 "count. A pattern in the numbers, not a cause.")]
    for name, title in (("new_in_last", f"First seen in {labels[-1]}"), ("gone_by_last", f"Fired in {labels[0]}, not in {labels[-1]}")):
        if len(t[name]):
            blocks += [Block("h3", f"{title} ({plural(len(t[name]), 'alert')})"), _alert_list(t[name])]
    caveats = [f.message for f in comp.ctx.dq.findings if f.level == "warning" and f.check != "gaps"] + comp.notes
    blocks += [Block("h2", "Caveats"), Block("bullets", caveats or ["No data-quality warnings."])]
    return blocks


def excel_tables(comp: MultiComparison) -> dict[str, pd.DataFrame]:
    """Dashboard tables in sheet order (numbered so the order survives alphabetical sorting)."""
    order = ["kpis", "period_totals", "mtta_coverage", "top_alerts", "persistent_trends", "step_regressions", "step_wins", "step_new",
             "step_resolved", "new_in_last", "gone_by_last"]
    tables = {f"{i:02d}_{name}": comp.tables[name] for i, name in enumerate(order, start=1)}
    tables["data_quality"] = comp.ctx.dq.to_frame()
    return tables


def write_multi_dashboard(comp: MultiComparison, out: Path) -> list[Path]:
    """Charts, dashboard.html, dashboard.pdf and dashboard.xlsx in `out`; returns the three main files."""
    out.mkdir(parents=True, exist_ok=True)
    charts = draw_multi_charts(comp, out / "charts")
    title = "Alert comparison: " + " vs ".join(comp.labels)
    subtitle = (f"{comp.ctx.panel['alert_key'].nunique()} distinct alerts across {len(comp.labels)} periods · counts per 30 days "
                "so periods of different length compare fairly · lower is better for every KPI")
    blocks = build_blocks(comp, charts)
    files = [out / "dashboard.html", out / "dashboard.pdf", out / "dashboard.xlsx"]
    files[0].write_text(to_html(title, subtitle, comp, blocks, charts), encoding="utf-8")  # kpis cards are not used here
    write_pdf(title, subtitle, comp, blocks, charts, files[1])
    write_results(excel_tables(comp), files[2])
    return files
