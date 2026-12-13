"""Render report blocks to Markdown and to one self-contained HTML file (section 20.3).

HTML: inline CSS, charts as base64 data URIs, all text escaped; no scripts, links, imports or remote resources.
"""

import base64
import html
import re
from pathlib import Path

import pandas as pd

from alert_analysis.report_blocks import Block
from alert_analysis.viz import Charts

CSS = """
body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b;background:#f9f9f7;margin:0}
main{max-width:1100px;margin:0 auto;padding:24px 32px;background:#fcfcfb}
h1{font-size:26px}h2{font-size:20px;margin-top:40px;border-bottom:1px solid #e1e0d9;padding-bottom:6px}h3{font-size:16px}
p,li{line-height:1.5;font-size:14px}.note{color:#52514e;font-style:italic}
table{border-collapse:collapse;margin:12px 0;font-size:13px}th,td{border-bottom:1px solid #e1e0d9;padding:4px 10px;text-align:left}
th{color:#52514e;font-weight:600}td{font-variant-numeric:tabular-nums}img{max-width:100%;margin:12px 0}
"""


def _md_cell(value: str) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _md_table(df: pd.DataFrame) -> str:
    header = "| " + " | ".join(_md_cell(c) for c in df.columns) + " |"
    rule = "| " + " | ".join("---" for _ in df.columns) + " |"
    rows = ["| " + " | ".join(_md_cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join([header, rule, *rows])


def to_markdown(title: str, subtitle: str, blocks: list[Block]) -> str:
    """Markdown with charts referenced as charts/<name>.png."""
    out = [f"# {title}", "", subtitle, ""]
    for b in blocks:
        if b.kind == "h2":
            out += [f"## {b.content}", ""]
        elif b.kind == "h3":
            out += [f"### {b.content}", ""]
        elif b.kind == "p":
            out += [str(b.content), ""]
        elif b.kind == "note":
            out += [f"> {b.content}", ""]
        elif b.kind == "bullets":
            out += [f"- {item}" for item in b.content] + [""]
        elif b.kind == "table":
            out += [_md_table(b.content), ""]
        elif b.kind == "chart":
            name, caption = b.content
            out += [f"![{caption}](charts/{name}.png)", ""]
    return "\n".join(out).rstrip() + "\n"


def _inline(text: str) -> str:
    """Escape, then turn **bold** and *italic* into tags."""
    escaped = html.escape(str(text))
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    return re.sub(r"\*(.+?)\*", r"<em>\1</em>", escaped)


def _html_table(df: pd.DataFrame) -> str:
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    rows = "".join("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in row) + "</tr>"
                   for row in df.itertuples(index=False))
    return f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"


def _image(path: Path, caption: str) -> str:
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f'<figure><img alt="{html.escape(caption)}" src="data:image/png;base64,{data}"></figure>'


def to_html(title: str, subtitle: str, blocks: list[Block], charts: Charts) -> str:
    """One self-contained HTML document."""
    body = [f"<h1>{html.escape(title)}</h1>", f"<p>{_inline(subtitle)}</p>"]
    for b in blocks:
        if b.kind in ("h2", "h3"):
            body.append(f"<{b.kind}>{html.escape(str(b.content))}</{b.kind}>")
        elif b.kind == "p":
            body.append(f"<p>{_inline(b.content)}</p>")
        elif b.kind == "note":
            body.append(f'<p class="note">{_inline(b.content)}</p>')
        elif b.kind == "bullets":
            body.append("<ul>" + "".join(f"<li>{_inline(item)}</li>" for item in b.content) + "</ul>")
        elif b.kind == "table":
            body.append(_html_table(b.content))
        elif b.kind == "chart":
            name, caption = b.content
            body.append(_image(charts.drawn[name][0], caption))
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
            f"<body><main>{''.join(body)}</main></body></html>\n")
