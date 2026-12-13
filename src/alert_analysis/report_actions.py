"""summary.md sections 11 and 12: prioritized recommendations, data quality and caveats."""

from __future__ import annotations

from typing import TYPE_CHECKING

from alert_analysis.quality import Finding
from alert_analysis.report_blocks import Block, num, table, text
from alert_analysis.report_sections import REGRESSION_TO_MEAN

if TYPE_CHECKING:
    from alert_analysis.pipeline import Context

TOP_RECOMMENDATIONS = 10
MAX_LISTED_ALERTS = 10
LIMITATION = ("Only means are available. Medians and percentiles of incident times cannot be computed, and a few long "
              "incidents can inflate a mean.")


def recommendations(ctx: Context) -> list[Block]:
    """11. Top 10 alert recommendations with evidence, then portfolio recommendations."""
    blocks = [Block("h2", "11. Prioritized recommendations")]
    recs = ctx.tables.get("recommendations")
    if recs is None or recs.empty:
        return blocks + [Block("note", "No recommendation rules matched.")]
    blocks.append(Block("p", "Rule-based and ranked by the priority score (weighted burden, HIGH volume, persistence and trend). "
                             "Patterns are described, not explained: each item is a hypothesis to check. What-if figures are "
                             "arithmetic on the latest period, not predictions."))
    priority = ctx.tables["priority"].set_index("alert_key") if "priority" in ctx.tables else None
    alerts = recs[recs["scope"] == "alert"].head(TOP_RECOMMENDATIONS)
    for rank, r in enumerate(alerts.to_dict("records"), start=1):
        bullets = [f"Pattern: {r['pattern']}. {r['reading']}", f"Evidence: {r['evidence']}",
                   f"Suggested actions: {r['actions']}.", f"What-if: {r['what_if']}", f"Confidence: {r['confidence']}."]
        if priority is not None and r["alert_key"] in priority.index:
            p = priority.loc[r["alert_key"]]
            bullets.append(f"Priority score {num(p['priority_score'], 2)} = burden {num(p['burden'], 2)}, HIGH volume "
                           f"{num(p['high_volume'], 2)}, persistence {num(p['persistence'], 2)}, trend {num(p['trend'], 2)} "
                           f"(weights {_weights(ctx.config)}).")
        blocks += [Block("h3", f"{rank}. {r['alert_description']}"), Block("bullets", bullets)]
    for r in recs[recs["scope"] == "portfolio"].to_dict("records"):
        blocks += [Block("h3", f"Portfolio: {r['alert_description']}"),
                   Block("bullets", [f"Evidence: {r['evidence']}", f"Suggested actions: {r['actions']}.",
                                     f"What-if: {r['what_if']}", f"Confidence: {r['confidence']}."])]
    return blocks


def _weights(config: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in config["priority_weights"].items())


def _finding_line(finding: Finding) -> str:
    line = f"[{finding.check}] {finding.message}" + ("" if finding.message.endswith(".") else ".")
    if finding.alerts:
        shown = ", ".join(finding.alerts[:MAX_LISTED_ALERTS])
        more = len(finding.alerts) - MAX_LISTED_ALERTS
        line += f" Alerts: {shown}" + (f" and {more} more" if more > 0 else "") + "."
    return line


def data_quality(ctx: Context) -> list[Block]:
    """12. Data quality and caveats."""
    blocks = [Block("h2", "12. Data quality and caveats")]
    totals = ctx.dq.tables.get("period_totals")
    if totals is not None:
        blocks.append(Block("p", "Period total = sum(frequency_count); compared with sum(Total Alerts) from the Alert Breakdown sheet."))
        blocks.append(table(totals, {"period_label": ("Period", text), "period_total": ("sum(frequency_count)", num),
                                     "breakdown_total": ("sum(Total Alerts)", num), "difference": ("Difference", num)}))
    findings = [f for f in ctx.dq.findings if f.check not in ("rows read", "open questions")]
    for level, title in (("warning", "Warnings"), ("info", "Information")):
        lines = [_finding_line(f) for f in findings if f.level == level]
        blocks += [Block("h3", f"{title} ({len(lines)})"), Block("bullets", lines) if lines else Block("note", "None.")]
    blocks += [Block("h3", "Caveats"), Block("bullets", caveats(ctx))]
    return blocks


def caveats(ctx: Context) -> list[str]:
    """Standing caveats plus the ones this data triggers."""
    out = [LIMITATION, "Patterns and hypotheses only: nothing in this report establishes a cause."]
    grains = set(ctx.panel["granularity"])
    if len(grains) > 1:
        out.append("Months and quarters appear in one series: counts are compared per 30 days, and a quarter averages out "
                   "spikes that a month would show. Distinct alerts and top-N share depend on period length.")
    out += [f.message for f in ctx.dq.findings if f.check == "overlap"]
    if "interventions" in ctx.tables and len(ctx.tables["interventions"]):
        out.append(REGRESSION_TO_MEAN)
    out += [f"Open question: {f.message}" for f in ctx.dq.findings if f.check == "open questions"]
    out += [f"Chart {name} skipped: {reason}." for name, reason in ctx.charts.skipped.items()]
    if "cross_period" in ctx.notes:
        out.append(ctx.notes["cross_period"])
    return out
