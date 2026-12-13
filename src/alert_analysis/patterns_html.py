"""One self-contained HTML page for the pattern analysis (dashboard.html), built from the Markdown reports.

Same rules as the other reports (section 20.3): inline CSS, charts as base64 data URIs, all text escaped, no scripts,
links or remote resources. It converts only the small Markdown subset the pattern reports use.
"""

import html
import re
from pathlib import Path

from alert_analysis.render import CSS, _image, _inline

IMAGE = re.compile(r"^!\[(.*)\]\((charts/[^)/]+\.png)\)$")


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def markdown_to_html(text: str, folder: Path, demote: bool = False) -> str:
    """Convert headings, bullets, tables, chart images and paragraphs. Images load from `folder`; missing ones are skipped."""
    out: list[str] = []
    lines, i = text.splitlines(), 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line:
            i += 1
        elif line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            level = min(level + (1 if demote else 0), 3)
            out.append(f"<h{level}>{html.escape(line.lstrip('#').strip())}</h{level}>")
            i += 1
        elif line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(f"<li>{_inline(lines[i][2:])}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            head, body = _cells(rows[0]), [_cells(r) for r in rows[2:]]
            out.append("<table><thead><tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>" for row in body)
                       + "</tbody></table>")
        elif IMAGE.match(line):
            caption, rel = IMAGE.match(line).groups()
            path = folder / rel
            if path.is_file():
                out.append(_image(path, caption))
            i += 1
        else:
            out.append(f"<p>{_inline(line)}</p>")
            i += 1
    return "\n".join(out)


def write_patterns_html(out: Path, title: str) -> Path:
    """dashboard.html from patterns.md and combined_upper_right.md in `out`."""
    body = markdown_to_html((out / "patterns.md").read_text(encoding="utf-8"), out)
    extra = out / "combined_upper_right.md"
    if extra.is_file():
        body += "\n" + markdown_to_html(extra.read_text(encoding="utf-8"), out, demote=True)
    page = (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
            f"<style>{CSS}</style></head><body><main>{body}</main></body></html>\n")
    path = out / "dashboard.html"
    path.write_text(page, encoding="utf-8")
    return path
