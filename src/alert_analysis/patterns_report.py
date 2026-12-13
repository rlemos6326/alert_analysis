"""Write the pattern report: dashboard.html, patterns.md, patterns.xlsx and the charts folder."""

from pathlib import Path

import pandas as pd

from alert_analysis.charts_patterns import SHORT, correlation_chart, pareto_chart, quadrant_chart, scatter_chart, shift_chart, trend_chart
from alert_analysis.excel import write_results
from alert_analysis.patterns import TOP_N, Patterns, pair_keys
from alert_analysis.patterns_html import write_patterns_html
from alert_analysis.viz import Charts


def draw_charts(res: Patterns, out: Path) -> Charts:
    """Three charts per period and one shift chart; a chart without data is recorded as skipped."""
    charts, folder = Charts(), out / "charts"
    min_count = res.ctx.config["min_count_for_ranking"]
    corr = res.tables["correlations"]
    for label in res.periods:
        frame = res.frames[label]
        draws = {
            f"{label}_correlations": lambda p, label=label: correlation_chart(corr[corr["period"] == label], label, p),
            f"{label}_count_vs_mttr": lambda p, label=label, frame=frame: scatter_chart(frame, label, min_count, p),
            f"{label}_pareto": lambda p, label=label, frame=frame: pareto_chart(frame, label, TOP_N * 2, p),
        }
        for name, draw in draws.items():
            if frame.empty:
                charts.skipped[name] = "no alerts fired in the period"
                continue
            path = folder / f"{name}.png"
            charts.drawn[name] = (path, draw(path))
    for a, b in res.pairs:
        finding_key, table_key = pair_keys(a, b, len(res.periods) > 2)
        shifts, name = res.tables[table_key], "shift" if len(res.periods) == 2 else f"shift_{a}_to_{b}"
        if shifts["rho_a"].notna().any() or shifts["rho_b"].notna().any():
            path = folder / ("shift_between_periods.png" if len(res.periods) == 2 else f"shift_{a}_to_{b}.png")
            charts.drawn[name] = (path, shift_chart(shifts, a, b, path))
        else:
            charts.skipped[name] = "too few alerts to compute correlations"
    trend = res.tables.get("correlation_trend")
    if trend is not None and trend[[f"rho_{x}" for x in res.periods]].notna().any().any():
        path = folder / "correlation_trend.png"
        charts.drawn["trend"] = (path, trend_chart(trend, res.periods, path))
    quad = res.tables["combined_upper_right"]
    path = folder / "combined_upper_right.png"
    charts.drawn["combined_upper_right"] = (path, quadrant_chart(
        res.tables["combined_alerts"], quad, res.combined["cut_count"], res.combined["cut_mttr"], res.periods, min_count, path))
    return charts


def write_upper_right(res: Patterns, out: Path, chart: Path) -> list[Path]:
    """combined_upper_right.md and .xlsx: alerts above the median count and MTTR over all periods combined."""
    quad, periods = res.tables["combined_upper_right"], " + ".join(res.periods)
    cut_count, cut_mttr = res.combined["cut_count"], res.combined["cut_mttr"]
    formats = {"frequency_count": "{:,.0f}", "mean_mtta_minutes": "{:,.0f}", "mean_mttr_minutes": "{:,.0f}",
               "high_share": "{:.0%}", "burden_mttr_min": "{:,.0f}"}
    for label in res.periods:
        formats[f"count_{label}"] = "{:,.0f}"
        formats[f"mttr_{label}"] = "{:,.0f}"
    combined = " combined" if len(res.periods) > 1 else ""
    lines = [f"# Frequent and slow alerts: {periods}{combined}", "",
             f"{len(quad)} alerts are above the median count ({cut_count:,.0f}) and the median MTTR ({cut_mttr:,.0f} min), "
             "ranked by burden (count x MTTR).", "",
             f"![{len(quad)} frequent and slow alerts](charts/{chart.name})", ""]
    lines += _md_table(quad.drop(columns=["alert_key"]), formats) + ["",
        "Counts are summed over the periods (if more than one); MTTA and MTTR are weighted by count; HIGH share is pooled. "
        "Medians are taken over alerts with at least "
        f"{res.ctx.config['min_count_for_ranking']} occurrences and a known MTTR. This lists where to look first; "
        "it does not say why these alerts are frequent or slow."]
    md, xlsx = out / "combined_upper_right.md", out / "combined_upper_right.xlsx"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_results({"upper_right": quad}, xlsx)
    return [md, xlsx]


def _md_table(df: pd.DataFrame, formats: dict[str, str]) -> list[str]:
    head = "| " + " | ".join(df.columns) + " |"
    lines = [head, "|" + "---|" * len(df.columns)]
    for row in df.itertuples(index=False):
        cells = []
        for column, value in zip(df.columns, row):
            if pd.isna(value):
                cells.append("n/a")
            elif column in formats:
                cells.append(formats[column].format(value))
            else:
                cells.append(str(value))
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def write_patterns(res: Patterns, out: Path) -> list[Path]:
    """Write patterns.md, patterns.xlsx and the charts; returns the paths written."""
    out.mkdir(parents=True, exist_ok=True)
    charts = draw_charts(res, out)
    lines = [f"# Alert patterns: {' and '.join(res.periods) if len(res.periods) < 3 else ', '.join(res.periods)}", "",
             "Patterns and correlations across alerts, analyzed per period and then compared. "
             "These are observations, not causes.", ""]
    corr = res.tables["correlations"]
    for label in res.periods:
        lines += [f"## {label}", ""] + [f"- {text}" for text in res.findings[label]] + [""]
        pairs = corr[(corr["period"] == label) & ~corr["by_definition"]].copy()
        pairs["pair"] = pairs["var_x"].map(SHORT) + " vs " + pairs["var_y"].map(SHORT)
        lines += _md_table(pairs[["pair", "n_alerts", "rho", "p_value", "strength"]],
                           {"rho": "{:+.2f}", "p_value": "{:.3f}"}) + [""]
        for key in (f"{label}_correlations", f"{label}_count_vs_mttr", f"{label}_pareto"):
            if key in charts.drawn:
                path, title = charts.drawn[key]
                lines += [f"![{title}](charts/{path.name})", ""]
        key = res.tables[f"bubble_key_{label}"[:31]]
        if len(key):
            lines += [f"Bubble key for the {label} count-vs-MTTR chart (numbered by count x MTTR):", ""] + _md_table(
                key.drop(columns=["burden_mttr_min"]), {"frequency_count": "{:,.0f}", "mean_mttr_minutes": "{:,.0f}",
                                                        "high_share": "{:.0%}"}) + [""]
        fam = res.tables["families"]
        fam = fam[fam["period"] == label].drop(columns=["period", "mttr_known_alerts"]).head(TOP_N)
        lines += [f"Alert families in {label}:", ""] + _md_table(fam, {
            "total_alerts": "{:,.0f}", "share": "{:.0%}", "weighted_mtta_minutes": "{:,.0f}",
            "weighted_mttr_minutes": "{:,.0f}"}) + [""]
    for a, b in res.pairs:
        finding_key, _ = pair_keys(a, b, len(res.periods) > 2)
        lines += [f"## {a} compared with {b}", ""]
        lines += [f"- {text}" for text in res.findings[finding_key]] + [""]
        key = "shift" if len(res.periods) == 2 else f"shift_{a}_to_{b}"
        if key in charts.drawn:
            path, title = charts.drawn[key]
            lines += [f"![{title}](charts/{path.name})", ""]
    if "trend" in res.findings:
        lines += [f"## Relationships across {', '.join(res.periods)}", ""] + [f"- {t}" for t in res.findings["trend"]] + [""]
        if "trend" in charts.drawn:
            path, title = charts.drawn["trend"]
            lines += [f"![{title}](charts/{path.name})", ""]
        lines += ["## Frequent and slow in every period", ""] + [f"- {t}" for t in res.findings["persistent"]] + [""]
        persistent = res.tables["persistent_all_periods"].drop(columns=["alert_key"]).head(TOP_N * 2)
        formats = {"frequency_count": "{:,.0f}", "mean_mtta_minutes": "{:,.0f}", "mean_mttr_minutes": "{:,.0f}",
                   "high_share": "{:.0%}", "burden_mttr_min": "{:,.0f}"}
        for label in res.periods:
            formats[f"count_{label}"] = formats[f"mttr_{label}"] = "{:,.0f}"
        if len(persistent):
            lines += _md_table(persistent[[c for c in persistent.columns if c not in ("high", "total_alerts")]], formats) + [""]
    lines += ["## Caveats", ""] + [f"- {note}" for note in res.notes]
    lines += [f"- Chart skipped ({name}): {why}." for name, why in charts.skipped.items()]
    md = out / "patterns.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    xlsx = out / "patterns.xlsx"
    write_results(res.tables, xlsx)
    extra = write_upper_right(res, out, charts.drawn["combined_upper_right"][0])
    page = write_patterns_html(out, f"Alert patterns: {' and '.join(res.periods) if len(res.periods) < 3 else ', '.join(res.periods)}")
    return [page, md, xlsx, *extra, *(p for p, _ in charts.drawn.values())]
