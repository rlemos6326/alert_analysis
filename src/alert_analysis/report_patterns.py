"""summary.md sections 8 to 10: HIGH and LOW, trends and patterns, anomalies and events."""

from __future__ import annotations

from typing import TYPE_CHECKING

from alert_analysis.report_blocks import Block, chart, insight, num, pct, table, text
from alert_analysis.report_sections import n_series, period_confidence
from alert_analysis.trends import ALERT_METRICS
from alert_analysis.wording import plural

if TYPE_CHECKING:
    from alert_analysis.pipeline import Context


def high_low(ctx: Context) -> list[Block]:
    """8. HIGH and LOW analysis."""
    blocks = [Block("h2", "8. HIGH and LOW analysis")]
    if "severity" not in ctx.tables:
        return blocks + [Block("note", "Not run (--only frequency).")]
    t = ctx.tables
    sev = t["severity"]
    high, total = sev["high"].sum(), sev["total_alerts"].sum()
    mixed = sev[sev["mixed_flag"]]
    blocks.append(insight(
        f"HIGH is {pct(high / total if total else float('nan'))} of alerts in {ctx.latest}.",
        f"{num(high)} HIGH and {num(sev['low'].sum())} LOW out of {num(total)}; the top {len(t['rank_high'])} HIGH alerts raise "
        f"{pct(t['rank_high']['share'].sum())} of all HIGH.",
        "frequent HIGH alerts page people, so they are the most costly noise.", "High"))
    fast = t["frequent_high"][t["frequent_high"]["fast_fix"]]
    blocks.append(Block("p", f"{len(fast)} of the top {len(t['frequent_high'])} HIGH alerts are repaired at or below the median "
                             f"MTTR ({num(t['frequent_high']['mttr_median_cut'].iloc[0] if len(t['frequent_high']) else float('nan'))} min): "
                             "candidates for downgrading or routing to a ticket instead of a page."))
    if len(fast):
        blocks.append(table(fast, {"alert_description": ("Alert", text), "high": ("HIGH", num),
                                   "share": ("Share of HIGH", lambda x: pct(x, 1)), "mean_mttr_minutes": ("MTTR (min)", lambda x: num(x, 1))}))
    blocks.append(Block("p", f"Severity mix: {plural(len(mixed), 'alert')} flagged as mixed (minority severity at least "
                             f"{pct(ctx.config['severity_mix_min_share'])}). Hypothesis: possibly inconsistent severity assignment."))
    if len(mixed):
        blocks.append(table(mixed, {"alert_description": ("Alert", text), "high": ("HIGH", num), "low": ("LOW", num),
                                    "minority_share": ("Minority share", pct)}))
    corr = t["high_share_vs_mtta"].iloc[0]
    blocks.append(Block("p", f"Observation: Spearman rank correlation between HIGH share and MTTA across {num(corr['n'])} alerts is "
                             f"{num(corr['rho'], 2)} (p = {num(corr['p_value'], 3)}). This is an association between alert means, "
                             "not evidence that severity changes response time."))
    return blocks + chart(ctx.charts, "08_high_low_top") + chart(ctx.charts, "09_high_share_histogram") + chart(ctx.charts, "17_severity_share")


def trends(ctx: Context) -> list[Block]:
    """9. Trends and patterns."""
    blocks = [Block("h2", "9. Trends and patterns")]
    if "alert_trends" not in ctx.tables:
        return blocks + [Block("note", ctx.notes.get("cross_period", "Not available."))]
    t, cfg = ctx.tables, ctx.config
    blocks.append(Block("p", f"Trends use {n_series(ctx)} non-overlapping periods on a date axis (slopes per 30 days). Labels: fewer "
                             f"than {cfg['min_periods_for_direction']} periods = insufficient data; fewer than "
                             f"{cfg['min_periods_for_trend_test']} = direction only; otherwise Kendall p below {cfg['trend_alpha']} "
                             f"is required. A direction also needs a fitted change of at least {cfg['min_abs_change_per_30d']} alerts "
                             f"per 30 days or {cfg['min_abs_change_minutes']} minutes."))
    blocks.append(table(t["portfolio_trends"], {"metric_name": ("Portfolio KPI", text), "n_periods": ("Periods", num),
                                                "pct_of_mean_per_30d": ("Slope, % of mean per 30 days", lambda x: num(x, 1)),
                                                "p_value": ("Kendall p", lambda x: num(x, 3)), "trend": ("Trend", text)}))
    moving = t["alert_trends"][t["alert_trends"]["direction"].isin(["rising", "falling"])
                               & ~t["alert_trends"]["trend"].isin(["no clear trend"])]
    blocks.append(Block("h3", f"Alerts with a trend ({len(moving)})"))
    blocks.append(table(moving, {"alert_description": ("Alert", text), "metric_name": ("Metric", text),
                                 "fitted_change": ("Fitted change over the span", lambda x: num(x, 1)),
                                 "p_value": ("Kendall p", lambda x: num(x, 3)), "trend": ("Trend", text)})
                  if len(moving) else Block("note", "No alert shows a trend that passes the guards."))
    chronic = t["chronic_offenders"]
    blocks.append(Block("h3", f"Chronic offenders ({len(chronic)})"))
    blocks.append(table(chronic, {"alert_description": ("Alert", text), "presence_share": ("Present in", pct),
                                  "top_share": (f"In top {cfg['top_n']}", pct), "mean_per_30d": ("Mean per 30 days", lambda x: num(x, 1))})
                  if len(chronic) else Block("note", "No chronic offenders."))
    blocks.append(Block("p", ctx.notes["seasonality"]))
    for name in ("11_heatmap", "12_small_multiples", "13_rank_bump"):
        blocks += chart(ctx.charts, name)
    return blocks + families(ctx) + forecast(ctx)


def families(ctx: Context) -> list[Block]:
    """Alert families rolled up (optional ML, with keyword fallback)."""
    if "family_summary" not in ctx.tables:
        return [Block("h3", "Alert families"), Block("note", ctx.notes.get("ml", "Not run."))]
    summary = ctx.tables["family_summary"]
    top = summary.iloc[0]
    blocks = [Block("h3", f"Alert families ({len(summary)})"),
              Block("p", f"Alerts with similar descriptions are grouped into families: {ctx.notes['families']}. Groupings are "
                         "suggestions for review in alert_families.csv; put corrections in alert_families_override.csv "
                         "(alert_description, family) in the input folder."),
              insight(f"The largest family, {top['family']}, is {pct(top['share'])} of volume in {ctx.latest}.",
                      f"{num(top['count_per_30d'])} alerts per 30 days from {num(top['alerts'])} alerts; trend: {top['trend']}.",
                      "a family that is large or rising may share a root cause worth one fix.",
                      period_confidence(n_series(ctx), ctx.config))]
    return blocks + [table(summary, {"family": ("Family", text), "alerts": ("Alerts", num),
                                     "count_per_30d": ("Per 30 days", num), "share": ("Share", lambda x: pct(x, 1)),
                                     "weighted_mttr_minutes": ("Weighted MTTR (min)", lambda x: num(x, 1)),
                                     "trend": ("Trend", text)})]


def forecast(ctx: Context) -> list[Block]:
    """Indicative next-period forecast."""
    blocks = [Block("h3", "Forecast (indicative)")]
    if "forecast" not in ctx.tables or ctx.tables["forecast"].empty:
        return blocks + [Block("note", ctx.notes.get("forecast", ctx.notes.get("ml", "Not run.")))]
    descriptions = ctx.panel.drop_duplicates("alert_key", keep="last").set_index("alert_key")["alert_description"]
    shown = ctx.tables["forecast"].assign(name=lambda d: [descriptions.get(k, s) for k, s in zip(d["alert_key"], d["series"])])
    blocks.append(Block("p", ctx.notes["forecast"]))
    blocks.append(table(shown, {"name": ("Series", text), "last_value": ("Latest per 30 days", lambda x: num(x, 1)),
                                "forecast": ("Next period", lambda x: num(x, 1)), "low": ("Low", lambda x: num(x, 1)),
                                "high": ("High", lambda x: num(x, 1)), "method": ("Method", text),
                                "chosen_mae": ("Backtest error (MAE)", lambda x: num(x, 1))}))
    return blocks + chart(ctx.charts, "19_forecast")


def anomalies(ctx: Context) -> list[Block]:
    """10. Anomalies and events."""
    blocks = [Block("h2", "10. Anomalies and events")]
    if "anomalies" not in ctx.tables:
        return blocks + [Block("note", ctx.notes.get("cross_period", "Not available."))]
    t, cfg = ctx.tables, ctx.config
    flags = t["anomalies"].assign(metric_name=t["anomalies"]["metric"].map(ALERT_METRICS))
    blocks.append(insight(
        f"{len(flags)} alert-period points are unusual against their own prior history.",
        f"Robust z of at least {cfg['robust_z_threshold']} plus the change guards; {ctx.notes['anomaly_summary']} "
        f"Ranked by burden, capped at {cfg['top_k_flags']}.",
        "with many alerts some flags occur by chance; check the top ones first.",
        period_confidence(n_series(ctx), cfg)))
    if len(flags):
        blocks.append(table(flags, {"alert_description": ("Alert", text), "metric_name": ("Metric", text),
                                    "period_label": ("Period", text), "value": ("Value", lambda x: num(x, 1)),
                                    "history_median": ("Prior median", lambda x: num(x, 1)), "robust_z": ("Robust z", lambda x: num(x, 1)),
                                    "method": ("Method", text)}))
    portfolio = t["portfolio_anomalies"]
    blocks.append(Block("p", f"Portfolio KPIs flagged: {len(portfolio)}."))
    if len(portfolio):
        blocks.append(table(portfolio, {"metric_name": ("KPI", text), "period_label": ("Period", text),
                                        "value": ("Value", lambda x: num(x, 1)), "history_median": ("Prior median", lambda x: num(x, 1))}))
    events = t["events"]
    blocks.append(Block("h3", f"Events: new and disappeared alerts ({len(events)})"))
    descriptions = ctx.panel.drop_duplicates("alert_key", keep="last").set_index("alert_key")["alert_description"]
    blocks.append(table(events.assign(alert_description=events["alert_key"].map(descriptions)),
                        {"alert_description": ("Alert", text), "status": ("Event", text),
                         "count_per_30d_0": ("Per 30 days before", lambda x: num(x, 1)),
                         "count_per_30d_1": ("Per 30 days after", lambda x: num(x, 1))})
                  if len(events) else Block("note", "No new or disappeared alerts."))
    blocks += chart(ctx.charts, "16_anomalies")
    blocks.append(Block("h3", "Unusual combinations (IsolationForest)"))
    blocks.append(Block("p", ctx.notes.get("unusual", ctx.notes.get("ml", "Not run.")) + " Each row is an alert-period whose "
                        "mix of volume, MTTA, MTTR and HIGH share is rare compared with all others; the explanation names the "
                        "features furthest from typical. The univariate flags above are the non-ML check."))
    unusual = t.get("unusual_combinations")
    if unusual is not None and len(unusual):
        blocks.append(table(unusual.head(cfg["top_k_flags"]), {
            "alert_description": ("Alert", text), "period_label": ("Period", text),
            "count_per_30d": ("Per 30 days", lambda x: num(x, 1)), "mean_mtta_minutes": ("MTTA (min)", lambda x: num(x, 1)),
            "mean_mttr_minutes": ("MTTR (min)", lambda x: num(x, 1)), "explanation": ("Why unusual", text)}))
    return blocks
