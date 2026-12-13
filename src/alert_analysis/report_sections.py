"""summary.md sections 1 to 7 (section 12 order). Every number comes from a computed table via f-strings."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

from alert_analysis.report_blocks import Block, chart, hours, insight, minutes, num, pct, table, text

if TYPE_CHECKING:
    from alert_analysis.pipeline import Context

KPI_FORMAT = {"high_share": "pct", "ack_share": "pct", "top_n_share": "pct", "distinct_alerts": "int",
              "alerts_per_30d": "int", "high_per_30d": "int", "low_per_30d": "int"}


def period_confidence(n_periods: int, config: dict) -> str:
    """Portfolio-level confidence from the number of trend-series periods."""
    rule = config["confidence"]
    return "High" if n_periods >= rule["high_periods"] else "Medium" if n_periods >= rule["medium_periods"] else "Low"


def n_series(ctx: Context) -> int:
    """Number of periods in the trend series."""
    return int(ctx.panel.loc[ctx.panel["in_series"], "period_label"].nunique())


def _kpi_value(kpi: str, value: float) -> str:
    kind = KPI_FORMAT.get(kpi, "min")
    return pct(value, 1) if kind == "pct" else num(value) if kind == "int" else num(value, 1)


def _change(row: dict | pd.Series, ref: str) -> str:
    if row[f"{ref}_status"] == "n/a":
        return "n/a"
    return f"{pct(row[f'{ref}_pct'], 0, signed=True)} {row[f'{ref}_status']} (vs {row[f'{ref}_period']})"


def headline(ctx: Context) -> list[Block]:
    """1. At most 5 bullets: KPI changes, biggest win, biggest regression, top priority."""
    bullets = []
    if "scoreboard_changes" in ctx.tables:
        sb = ctx.tables["scoreboard_changes"]
        latest = sb[sb["period_label"] == ctx.latest].set_index("kpi")
        a, e = latest.loc["alerts_per_30d"], latest.loc["weighted_e2e_minutes"]
        bullets.append(f"Alerts per 30 days in {ctx.latest}: {num(a['value'])}, {_change(a, 'previous')}; "
                       f"{_change(a, 'baseline')}.")
        bullets.append(f"Weighted end-to-end time (= MTTR, includes MTTA): {minutes(e['value'])}, {_change(e, 'previous')}.")
        for name, label in (("wins", "Biggest win"), ("regressions", "Biggest regression")):
            if len(ctx.tables[name]):
                r = ctx.tables[name].iloc[0]
                bullets.append(f"{label}: {_description(ctx, r['alert_key'])} (count {r['status']}, time {r['time_status']}; "
                               f"{hours(r['impact_burden_per_30d'], True)} of end-to-end time per 30 days).")
    elif "alerts" in ctx.tables:
        k = ctx.tables["kpis_by_period"].set_index("period_label").loc[ctx.latest]
        bullets.append(f"{ctx.latest}: {num(k['total_alerts'])} alerts, weighted MTTA {minutes(k['weighted_mtta_minutes'])}, "
                       f"weighted MTTR {minutes(k['weighted_mttr_minutes'])}.")
    recs = ctx.tables.get("recommendations")
    if recs is not None and len(recs) and recs.iloc[0]["scope"] == "alert":
        r = recs.iloc[0]
        bullets.append(f"Top priority: {r['alert_description']}: {r['pattern']} (confidence {r['confidence']}).")
    return [Block("h2", "1. Headline"), Block("bullets", bullets[:5])]


def _description(ctx: Context, key: str) -> str:
    rows = ctx.panel[ctx.panel["alert_key"] == key]
    return str(rows["alert_description"].iloc[-1]) if len(rows) else key


def scoreboard(ctx: Context) -> list[Block]:
    """2. KPI scoreboard for the latest period."""
    blocks = [Block("h2", "2. Scoreboard")]
    if "scoreboard_changes" not in ctx.tables:
        return blocks + [Block("note", ctx.notes.get("cross_period", "Not available."))]
    sb = ctx.tables["scoreboard_changes"]
    latest = sb[sb["period_label"] == ctx.latest].copy()
    latest["shown"] = [_kpi_value(k, v) for k, v in zip(latest["kpi"], latest["value"])]
    for ref in ("previous", "year_ago", "baseline"):
        latest[ref] = [_change(r, ref) for r in latest.to_dict("records")]
    blocks.append(Block("p", f"Latest period: {ctx.latest} ({latest['granularity'].iloc[0]}). Lower is better for every KPI; "
                             f"changes within the flat tolerance are labelled flat."))
    blocks.append(table(latest, {"kpi_name": ("KPI", text), "shown": ("Value", text), "previous": ("vs previous", text),
                                 "year_ago": ("vs same period last year", text), "baseline": ("vs baseline", text)}))
    return blocks + chart(ctx.charts, "10_kpi_trends")


def improved_worse(ctx: Context) -> list[Block]:
    """3. What improved and what got worse."""
    blocks = [Block("h2", "3. What improved and what got worse")]
    if "wins" not in ctx.tables:
        return blocks + [Block("note", ctx.notes.get("cross_period", "Not available."))]
    t, conf = ctx.tables, period_confidence(n_series(ctx), ctx.config)
    parts = t["count_decomposition"].set_index("component")["alerts_per_30d"]
    change = parts["end"] - parts["start"]
    blocks.append(insight(
        f"Alerts per 30 days moved {num(change, 0, signed=True)} from {t['count_decomposition']['from_period'].iloc[0]} to {ctx.latest}.",
        f"New alerts {num(parts['new alerts'], 0, True)}, disappeared {num(parts['disappeared alerts'], 0, True)}, increases "
        f"{num(parts['increases'], 0, True)}, decreases {num(parts['decreases'], 0, True)}.",
        "the largest component shows whether the change comes from new alerts or from existing ones.", conf))
    e2e = t["time_decomposition"].iloc[-1]
    blocks.append(insight(
        f"Weighted end-to-end time changed {num(e2e['change'], 1, True)} min.",
        f"Rate effect (the same alerts got faster or slower) {num(e2e['rate'], 1, True)} min; mix effect (a shift in which "
        f"alerts dominate) {num(e2e['mix'], 1, True)} min.",
        "a rate effect points at response work; a mix effect points at which alerts fire.", conf))
    columns = {"alert_key": ("Alert", lambda k: _description(ctx, k)), "status": ("Count", text), "time_status": ("Time", text),
               "count_per_30d_0": ("Per 30 days before", lambda x: num(x, 1)), "count_per_30d_1": ("Per 30 days after", lambda x: num(x, 1)),
               "e2e_change": ("End-to-end change", lambda x: minutes(x, True)),
               "impact_burden_per_30d": ("Burden change per 30 days", lambda x: hours(x, True))}
    for name in ("wins", "regressions"):
        blocks.append(Block("h3", f"{name.capitalize()} ({len(t[name])})"))
        blocks.append(table(t[name].head(10), columns) if len(t[name]) else Block("note", f"No {name} passed the guards."))
    blocks += chart(ctx.charts, "18_wins_regressions") + chart(ctx.charts, "14_count_waterfall") + chart(ctx.charts, "15_rate_vs_mix")
    return blocks + interventions(ctx)


REGRESSION_TO_MEAN = ("Before/after comparisons are indicative, not proof: alerts chosen for being the worst tend to improve "
                      "anyway (regression to the mean), and other changes happen at the same time.")


def interventions(ctx: Context) -> list[Block]:
    """Before/after for each intervention in interventions.csv."""
    table_ = ctx.tables.get("interventions")
    if table_ is None or table_.empty:
        return [Block("h3", "Interventions"), Block("note", "No interventions.csv in the input folder, or no rows matched.")]
    shown = table_.assign(target=[("All alerts" if k == "all" else _description(ctx, k)) for k in table_["alert_key"]],
                          when=table_["date"].dt.strftime("%Y-%m-%d"))
    change = lambda x: num(x, 1, signed=True)  # noqa: E731
    return [Block("h3", f"Interventions: is what we did working? ({len(table_)})"),
            Block("p", "Trend-series periods that end before the date are compared with periods that start on or after it; "
                       "a period containing the date is left out. " + REGRESSION_TO_MEAN),
            table(shown, {"when": ("Date", text), "target": ("Applies to", text), "action": ("Action", text),
                          "periods_before": ("Periods before", num), "periods_after": ("Periods after", num),
                          "per_30d_before": ("Per 30 days before", lambda x: num(x, 1)),
                          "per_30d_after": ("Per 30 days after", lambda x: num(x, 1)), "per_30d_change": ("Change", change),
                          "mtta_change": ("MTTA change (min)", change), "mttr_change": ("MTTR change (min)", change)})]


def _time_columns(column: str, burden: str) -> dict:
    return {"rank": ("#", num), "alert_description": ("Alert", text), "frequency_count": ("Count", num),
            column: ("Mean", minutes), burden: ("Burden", hours)}


def most_frequent(ctx: Context) -> list[Block]:
    """4. Most frequent alerts."""
    blocks = [Block("h2", "4. Most frequent alerts")]
    if "rank_frequency" not in ctx.tables:
        return blocks + [Block("note", "Not run (--only breakdown).")]
    t = ctx.tables
    pareto = t["pareto_summary"].set_index(["measure", "level"])["alerts_needed"]
    level = max(ctx.config["pareto_levels"])
    k = t["kpis_by_period"].set_index("period_label").loc[ctx.latest]
    blocks.append(insight(
        f"{num(pareto[('alerts (volume)', level)])} of {num(k['distinct_alerts'])} alerts cause {pct(level)} of alert volume in {ctx.latest}.",
        f"Total {num(k['total_alerts'])} alerts; the top {ctx.config['top_n']} are {pct(k['top_n_share'])}; Gini {num(k['gini'], 2)}.",
        "reducing a handful of alerts moves the total; start with the top of this list.", "High"))
    blocks.append(table(t["rank_frequency"], {"rank": ("#", num), "alert_description": ("Alert", text),
                                              "frequency_count": ("Count", num), "share": ("Share", lambda x: pct(x, 1)),
                                              "cum_share": ("Cumulative", lambda x: pct(x, 1))}))
    return blocks + chart(ctx.charts, "01_pareto_counts") + chart(ctx.charts, "02_top_frequency")


def highest_mtta(ctx: Context) -> list[Block]:
    """5. Highest MTTA, by mean and by burden."""
    blocks = [Block("h2", "5. Highest MTTA")]
    if "rank_mtta_mean" not in ctx.tables:
        return blocks + [Block("note", "Not run (--only breakdown).")]
    t, k = ctx.tables, ctx.tables["kpis_by_period"].set_index("period_label").loc[ctx.latest]
    blocks.append(Block("p", f"Weighted MTTA in {ctx.latest}: {minutes(k['weighted_mtta_minutes'])} (unweighted mean of alert means: "
                             f"{minutes(k['unweighted_mean_of_alert_mtta'])}). Rankings include alerts with at least "
                             f"{ctx.config['min_count_for_ranking']} occurrences. The mean says how bad each occurrence is; burden "
                             "(count x mean) says how much the alert costs overall, and fix priority usually follows burden."))
    blocks += [Block("h3", "By mean"), table(t["rank_mtta_mean"], _time_columns("mean_mtta_minutes", "burden_mtta_min")),
               Block("h3", "By burden"), table(t["rank_mtta_burden"], _time_columns("mean_mtta_minutes", "burden_mtta_min"))]
    return blocks + chart(ctx.charts, "03_top_mtta")


def highest_mttr(ctx: Context) -> list[Block]:
    """6. Highest MTTR and longest end-to-end time."""
    blocks = [Block("h2", "6. Highest MTTR and longest end-to-end time")]
    if "rank_mttr_mean" not in ctx.tables:
        return blocks + [Block("note", "Not run (--only breakdown).")]
    t, k = ctx.tables, ctx.tables["kpis_by_period"].set_index("period_label").loc[ctx.latest]
    blocks.append(Block("p", f"Weighted MTTR (end-to-end, includes MTTA) {minutes(k['weighted_mttr_minutes'])}, "
                             f"of which {pct(k['ack_share'])} is waiting for acknowledgement. "
                             f"Distribution of alert means, not incident times: MTTR p50 {minutes(k['alert_means_mttr_p50'])}, "
                             f"p90 {minutes(k['alert_means_mttr_p90'])}, p95 {minutes(k['alert_means_mttr_p95'])}."))
    for title, mean_table, burden_table, column, burden in (
            ("MTTR", "rank_mttr_mean", "rank_mttr_burden", "mean_mttr_minutes", "burden_mttr_min"),
            ("End-to-end (= MTTR)", "rank_e2e_mean", "rank_e2e_burden", "mean_ttr_total_minutes", "burden_total_min")):
        blocks += [Block("h3", f"{title} by mean"), table(t[mean_table], _time_columns(column, burden)),
                   Block("h3", f"{title} by burden"), table(t[burden_table], _time_columns(column, burden))]
    return blocks + chart(ctx.charts, "04_top_mttr") + chart(ctx.charts, "05_burden_split") + chart(ctx.charts, "07_mtta_vs_mttr")


def burden_pareto(ctx: Context) -> list[Block]:
    """7. Burden and Pareto: where effort pays off."""
    blocks = [Block("h2", "7. Burden and Pareto: where effort pays off")]
    if "classification" not in ctx.tables:
        return blocks + [Block("note", "Not run (--only breakdown).")]
    t = ctx.tables
    pareto = t["pareto_summary"].set_index(["measure", "level"])["alerts_needed"]
    level = max(ctx.config["pareto_levels"])
    blocks.append(insight(
        f"Volume and cost are concentrated differently.",
        f"{num(pareto[('alerts (volume)', level)])} alerts reach {pct(level)} of volume; {num(pareto[('end-to-end burden', level)])} "
        f"alerts reach {pct(level)} of end-to-end burden.",
        "the noisiest alerts are not always the costliest; use burden to pick what to fix first.", "High"))
    quadrants = t["classification"].groupby(["quadrant", "reading"]).agg(alerts=("alert_key", "size"),
                                                                         burden=("burden_total_min", "sum")).reset_index()
    blocks.append(table(quadrants, {"quadrant": ("Quadrant (frequency vs MTTR)", text), "reading": ("Reading", text),
                                    "alerts": ("Alerts", num), "burden": ("Burden", hours)}))
    blocks.append(Block("h3", "What-if (arithmetic, not a prediction)"))
    blocks.append(table(t["what_if"], {"scenario": ("Scenario", text), "before": ("Now", lambda x: num(x, 1)),
                                       "after": ("If", lambda x: num(x, 1)), "unit": ("Unit", text)}))
    return blocks + chart(ctx.charts, "06_frequency_vs_mttr")
