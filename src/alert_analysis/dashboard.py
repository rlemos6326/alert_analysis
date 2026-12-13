"""Two-period comparison dashboard: one self-contained HTML page, a PDF and an Excel workbook.

Every number comes from the computed tables through the report_blocks formatters. No causal claims.
"""

import html
import textwrap
from pathlib import Path

import pandas as pd
from matplotlib.backends.backend_pdf import PdfPages

from alert_analysis.charts_comparison import draw_comparison_charts
from alert_analysis.compare import NOTABLE, Comparison
from alert_analysis.coverage import DEFAULT_WARN_SHARE, coverage_blocks
from alert_analysis.excel import write_results
from alert_analysis.render import CSS, _html_table, _image, _inline
from alert_analysis.report_blocks import Block, hours, minutes, num, pct, text
from alert_analysis.viz import INK, INK_2, SURFACE, plt, plural

VERDICT = {"improving": "better", "worsening": "worse", "flat": "flat", "n/a": "n/a"}
EXTRA_CSS = """
.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0}
.card{border:1px solid #e1e0d9;border-radius:8px;padding:12px 14px;background:#fff}
.card .name{color:#52514e;font-size:12px}.card .value{font-size:26px;font-weight:600;margin:4px 0}
.card .was{color:#52514e;font-size:12px}.card .delta{font-size:13px;font-weight:600;margin-top:4px}
.card.worse .delta{color:#c2410c}.card.better .delta{color:#1d4ed8}.card.flat .delta,.card.na .delta{color:#52514e}
ul.headline li{font-size:15px;margin-bottom:6px}
"""
PAGE = (8.27, 11.69)


def fmt_value(kind: str, value: float, signed: bool = False) -> str:
    """KPI value by kind: pct, int or minutes."""
    if kind == "pct":
        return pct(value, 1, signed)
    return num(value, 0 if kind == "int" else 1, signed)


def _change_text(row: pd.Series) -> str:
    delta = fmt_value(row["kind"], row["change"], signed=True)
    if row["kind"] == "pct":
        return f"{delta.replace('%', '')} pts, {VERDICT[row['status']]}"
    return f"{pct(row['change_pct'], 0, signed=True)}, {delta}, {VERDICT[row['status']]}" if pd.notna(row["change_pct"]) \
        else f"{delta}, {VERDICT[row['status']]}"


def headline_bullets(comp: Comparison) -> list[str]:
    """At most 5 generated bullets: volume, HIGH, time, biggest regression and win, top priority."""
    t, a, b = comp.tables, comp.before, comp.after
    k = t["kpis"].set_index("kpi")
    bullets = []
    for key, label in (("alerts_per_30d", "Alerts per 30 days"), ("high_per_30d", "HIGH alerts per 30 days")):
        r = k.loc[key]
        bullets.append(f"{label}: {num(r['before'])} in {a}, {num(r['after'])} in {b} ({_change_text(r)}).")
    e, mt, mr = k.loc["weighted_e2e_minutes"], k.loc["weighted_mtta_minutes"], k.loc["weighted_mttr_minutes"]
    bullets.append(f"Weighted end-to-end time (= MTTR, includes MTTA): {minutes(e['before'])} to {minutes(e['after'])} ({_change_text(e)}); "
                   f"MTTA {minutes(mt['before'])} to {minutes(mt['after'])}, MTTR {minutes(mr['before'])} to {minutes(mr['after'])}.")
    parts = []
    for name, label in (("regressions", "Biggest regression"), ("wins", "Biggest win")):
        if len(t[name]):
            row = t[name].iloc[0]
            parts.append(f"{label}: {row['alert_description']} ({hours(row['impact_burden_per_30d'], signed=True)} burden per 30 days, "
                         f"{row['status'].lower()})")
    bullets.append("; ".join(parts) + "." if parts else "No alert changed enough to count as a win or regression.")
    bullets.append(f"{plural(len(t['new_alerts']), 'new alert')} and {plural(len(t['resolved_alerts']), 'alert')} that "
                   f"no longer fired. Top priority in {b}: {t['priority'].iloc[0]['alert_description']}." if len(t["priority"])
                   else f"{plural(len(t['new_alerts']), 'new alert')} and {plural(len(t['resolved_alerts']), 'alert')} that no longer fired.")
    return bullets


def _movers(df: pd.DataFrame, a: str, b: str) -> Block:
    rows = df.head(NOTABLE)
    out = pd.DataFrame({
        "Alert": rows["alert_description"].map(text),
        f"Per 30 days {a}": rows["count_per_30d_0"].map(lambda v: num(v, 1)),
        f"Per 30 days {b}": rows["count_per_30d_1"].map(lambda v: num(v, 1)),
        f"End-to-end min {a}": rows["mean_ttr_total_minutes_0"].map(lambda v: num(v, 1)),
        f"End-to-end min {b}": rows["mean_ttr_total_minutes_1"].map(lambda v: num(v, 1)),
        "Count / time": rows["status"] + " / " + rows["time_status"],
        "Burden change": rows["impact_burden_per_30d"].map(lambda v: hours(v, signed=True) + " per 30 d"),
    })
    return Block("table", out.reset_index(drop=True))


def _appearing(df: pd.DataFrame, column: str, header: str) -> Block:
    rows = df.head(NOTABLE)
    out = pd.DataFrame({"Alert": rows["alert_description"].map(text), header: rows[column].map(lambda v: num(v, 1))})
    return Block("table", out.reset_index(drop=True))


def build_blocks(comp: Comparison, charts) -> list[Block]:
    """Dashboard content in reading order."""
    t, a, b = comp.tables, comp.before, comp.after
    blocks = [Block("h2", "Headlines"), Block("headline", headline_bullets(comp)), Block("kpis", t["kpis"])]
    for name in ("c1_totals", "c4_movers"):
        blocks.append(Block("chart", (name, charts.drawn[name][1])) if name in charts.drawn
                      else Block("note", f"Chart not drawn: {charts.skipped[name]}."))
    warn = comp.ctx.config.get("mtta_missing_warn_share", DEFAULT_WARN_SHARE)
    blocks += coverage_blocks(t["mtta_coverage"], warn)
    blocks += [Block("h2", "What changed"), Block("chart", ("c2_count_waterfall", charts.drawn["c2_count_waterfall"][1])),
               Block("chart", ("c3_rate_mix", charts.drawn["c3_rate_mix"][1])),
               Block("note", "Rate: the same alerts got faster or slower. Mix: a shift in which alerts dominate. "
                             "Rate plus mix equals the total change.")]
    if len(t["regressions"]):
        blocks += [Block("h3", f"Biggest regressions (top {NOTABLE})"), _movers(t["regressions"], a, b)]
    if len(t["wins"]):
        blocks += [Block("h3", f"Biggest wins (top {NOTABLE})"), _movers(t["wins"], a, b)]
    if len(t["new_alerts"]):
        blocks += [Block("h3", f"New in {b}"), _appearing(t["new_alerts"], "count_per_30d_1", f"Per 30 days {b}")]
    if len(t["resolved_alerts"]):
        blocks += [Block("h3", f"No longer firing in {b}"), _appearing(t["resolved_alerts"], "count_per_30d_0", f"Per 30 days {a}")]
    p = t["priority"]
    if len(p):
        top = pd.DataFrame({"Rank": p["priority_rank"].astype(str), "Alert": p["alert_description"].map(text),
                            "Score": p["priority_score"].map(lambda v: num(v, 2)),
                            f"Burden {b} (alert-hours)": (p["burden_total_min"] / 60).map(lambda v: num(v, 0))})
        blocks += [Block("h2", "Fix first"), Block("table", top.reset_index(drop=True)),
                   Block("note", "Score = weighted ranks of burden, HIGH volume and persistence; arithmetic on the data, not a prediction.")]
    caveats = [f.message for f in comp.ctx.dq.findings if f.level == "warning" and f.check != "gaps"] + comp.notes
    blocks += [Block("h2", "Caveats"), Block("bullets", caveats or ["No data-quality warnings."])]
    return blocks


def _cards(kpis: pd.DataFrame, a: str) -> str:
    cards = []
    for row in kpis.itertuples(index=False):
        r = pd.Series(row._asdict())
        cls = {"improving": "better", "worsening": "worse", "flat": "flat"}.get(r["status"], "na")
        cards.append(f'<div class="card {cls}"><div class="name">{html.escape(r["kpi_name"])}</div>'
                     f'<div class="value">{fmt_value(r["kind"], r["after"])}</div>'
                     f'<div class="was">{html.escape(a)}: {fmt_value(r["kind"], r["before"])}</div>'
                     f'<div class="delta">{html.escape(_change_text(r))}</div></div>')
    return f'<div class="cards">{"".join(cards)}</div>'


def to_html(title: str, subtitle: str, comp: Comparison, blocks: list[Block], charts) -> str:
    """One self-contained HTML document: inline CSS, charts as base64, no scripts or remote resources."""
    body = [f"<h1>{html.escape(title)}</h1>", f"<p>{_inline(subtitle)}</p>"]
    for blk in blocks:
        if blk.kind in ("h2", "h3"):
            body.append(f"<{blk.kind}>{html.escape(str(blk.content))}</{blk.kind}>")
        elif blk.kind == "headline":
            body.append('<ul class="headline">' + "".join(f"<li>{_inline(i)}</li>" for i in blk.content) + "</ul>")
        elif blk.kind == "kpis":
            body.append(_cards(blk.content, comp.before))
        elif blk.kind == "note":
            body.append(f'<p class="note">{_inline(blk.content)}</p>')
        elif blk.kind == "bullets":
            body.append("<ul>" + "".join(f"<li>{_inline(i)}</li>" for i in blk.content) + "</ul>")
        elif blk.kind == "table":
            body.append(_html_table(blk.content))
        elif blk.kind == "chart":
            body.append(_image(charts.drawn[blk.content[0]][0], blk.content[1]))
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title><style>{CSS}{EXTRA_CSS}</style></head>"
            f"<body><main>{''.join(body)}</main></body></html>\n")


class _Pager:
    """Lays blocks out on A4 pages with a top-down cursor."""

    def __init__(self, pdf: PdfPages) -> None:
        self.pdf, self.fig, self.y = pdf, None, 0.0

    def _new_page(self) -> None:
        self.close()
        self.fig = plt.figure(figsize=PAGE, facecolor=SURFACE)
        self.y = 0.96

    def close(self) -> None:
        if self.fig is not None:
            self.pdf.savefig(self.fig)
            plt.close(self.fig)
            self.fig = None

    def _room(self, height: float) -> None:
        if self.fig is None or self.y - height < 0.04:
            self._new_page()

    def text(self, content: str, size: float = 9, weight: str = "normal", color: str = INK, width: int = 95, indent: str = "") -> None:
        lines = textwrap.wrap(content, width=int(width * 9 / size)) or [""]
        step = size * 1.5 / 72 / PAGE[1]
        for i, line in enumerate(lines):
            self._room(step)
            self.fig.text(0.06, self.y, (indent if i else "") + line, fontsize=size, fontweight=weight, color=color, va="top")
            self.y -= step
        self.y -= step * 0.3

    def table(self, df: pd.DataFrame) -> None:
        wrapped = [[textwrap.fill(str(v), 34) for v in row] for row in df.itertuples(index=False)]
        heads = [textwrap.fill(str(c), 14) for c in df.columns]
        step = 7 * 1.4 / 72 / PAGE[1]
        heights = [max(c.count("\n") + 1 for c in row) * step + step * 0.4 for row in [heads, *wrapped]]
        self._room(sum(heights))
        widths = [max(len(line) for cell in [heads[i], *[r[i] for r in wrapped]] for line in cell.split("\n")) + 2
                  for i in range(len(heads))]
        total = sum(widths)
        ax = self.fig.add_axes((0.06, self.y - sum(heights), 0.88, sum(heights)))
        ax.axis("off")
        grid = ax.table(cellText=wrapped, colLabels=heads, colWidths=[w / total for w in widths], loc="center", cellLoc="left")
        grid.auto_set_font_size(False)
        grid.set_fontsize(7)
        for (row, _), cell in grid.get_celld().items():
            cell.set_height(heights[row] / sum(heights))
            cell.set_edgecolor("#e1e0d9")
            cell.get_text().set_color(INK_2 if row == 0 else INK)
            cell.set_facecolor(SURFACE)
        self.y -= sum(heights) + step

    def chart(self, path: Path) -> None:
        image = plt.imread(path)
        height = 0.88 * PAGE[0] / PAGE[1] * image.shape[0] / image.shape[1]
        self._room(height)
        ax = self.fig.add_axes((0.06, self.y - height, 0.88, height))
        ax.imshow(image)
        ax.axis("off")
        self.y -= height + 0.01


def write_pdf(title: str, subtitle: str, comp: Comparison, blocks: list[Block], charts, path: Path) -> None:
    """Multi-page PDF of the same content (matplotlib only; no creation date so reruns are identical)."""
    with PdfPages(path, metadata={"Title": title, "Creator": "alert_analysis", "Producer": "matplotlib", "CreationDate": None}) as pdf:
        pager = _Pager(pdf)
        pager._new_page()
        pager.text(title, size=16, weight="bold", width=60)
        pager.text(subtitle, size=8.5, color=INK_2)
        for blk in blocks:
            if blk.kind == "h2":
                pager.y -= 0.01
                pager.text(str(blk.content), size=13, weight="bold", width=60)
            elif blk.kind == "h3":
                pager.text(str(blk.content), size=10.5, weight="bold", width=70)
            elif blk.kind == "headline" or blk.kind == "bullets":
                for item in blk.content:
                    pager.text("• " + item.replace("**", "").replace("*", ""), indent="  ")
            elif blk.kind == "note":
                pager.text(str(blk.content).replace("*", ""), size=8, color=INK_2)
            elif blk.kind == "kpis":
                k = blk.content
                pager.table(pd.DataFrame({
                    "KPI": k["kpi_name"], comp.before: [fmt_value(r.kind, r.before) for r in k.itertuples()],
                    comp.after: [fmt_value(r.kind, r.after) for r in k.itertuples()],
                    "Change": [_change_text(pd.Series(r._asdict())) for r in k.itertuples()]}))
            elif blk.kind == "table":
                pager.table(blk.content)
            elif blk.kind == "chart":
                pager.chart(charts.drawn[blk.content[0]][0])
        pager.close()


def excel_tables(comp: Comparison) -> dict[str, pd.DataFrame]:
    """Dashboard tables in sheet order (numbered so the order survives alphabetical sorting)."""
    t = comp.tables
    order = [("kpis", "01_kpis"), ("period_totals", "02_period_totals"), ("mtta_coverage", "03_mtta_coverage"), ("regressions", "04_regressions"),
             ("wins", "05_wins"), ("new_alerts", "06_new_alerts"), ("resolved_alerts", "07_resolved_alerts"),
             ("priority", "08_priority"), ("count_decomposition", "09_count_decomposition"),
             ("time_decomposition", "10_time_decomposition"), ("time_contributions", "11_time_contributions"),
             ("movement", "12_movement")]
    tables = {sheet: t[name] for name, sheet in order}
    tables["data_quality"] = comp.ctx.dq.to_frame()
    return tables


def write_dashboard(comp: Comparison, out: Path) -> list[Path]:
    """Charts, dashboard.html, dashboard.pdf and dashboard.xlsx in `out`; returns the three main files."""
    out.mkdir(parents=True, exist_ok=True)
    charts = draw_comparison_charts(comp.tables, comp.before, comp.after, out / "charts")
    title = f"Alert comparison: {comp.before} vs {comp.after}"
    panel = comp.ctx.panel
    subtitle = (f"{panel['alert_key'].nunique()} distinct alerts across the two periods · counts per 30 days so periods of "
                f"different length compare fairly · lower is better for every KPI")
    blocks = build_blocks(comp, charts)
    files = [out / "dashboard.html", out / "dashboard.pdf", out / "dashboard.xlsx"]
    files[0].write_text(to_html(title, subtitle, comp, blocks, charts), encoding="utf-8")
    write_pdf(title, subtitle, comp, blocks, charts, files[1])
    write_results(excel_tables(comp), files[2])
    return files
