"""Assemble the twelve report sections and write summary.md, report.html and results.xlsx (section 12)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from alert_analysis import report_actions, report_patterns, report_sections
from alert_analysis.excel import write_results
from alert_analysis.render import to_html, to_markdown
from alert_analysis.report_blocks import Block

if TYPE_CHECKING:
    from alert_analysis.pipeline import Context

TITLE = "Alert analysis report"
SECTIONS = [
    report_sections.headline, report_sections.scoreboard, report_sections.improved_worse, report_sections.most_frequent,
    report_sections.highest_mtta, report_sections.highest_mttr, report_sections.burden_pareto, report_patterns.high_low,
    report_patterns.trends, report_patterns.anomalies, report_actions.recommendations, report_actions.data_quality,
]


def build_blocks(ctx: Context) -> list[Block]:
    """All sections in the order of section 12."""
    return [block for section in SECTIONS for block in section(ctx)]


def subtitle(ctx: Context) -> str:
    """One line describing the periods, workbooks and alerts covered."""
    labels = ctx.panel.drop_duplicates("period_label")["period_label"].tolist()
    return (f"Latest period: {ctx.latest} · {len(labels)} periods from {labels[0]} to {labels[-1]} · "
            f"{len(ctx.result.files)} workbooks · {ctx.panel['alert_key'].nunique()} distinct alerts")


def write_reports(ctx: Context) -> None:
    """summary.md, report.html and results.xlsx in ctx.out."""
    blocks = build_blocks(ctx)
    (ctx.out / "summary.md").write_text(to_markdown(TITLE, subtitle(ctx), blocks), encoding="utf-8")
    (ctx.out / "report.html").write_text(to_html(TITLE, subtitle(ctx), blocks, ctx.charts), encoding="utf-8")
    tables = {**ctx.tables, "period_totals": ctx.dq.tables["period_totals"], "data_quality": ctx.dq.to_frame()}
    write_results(tables, ctx.out / "results.xlsx")
