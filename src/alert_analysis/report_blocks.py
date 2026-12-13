"""Report building blocks and number formatting. Content is built once and rendered to Markdown and HTML.

Every number shown comes from a computed table through these formatters; missing values print as "n/a".
"""

from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from alert_analysis.viz import Charts


@dataclass
class Block:
    """kind: h2, h3, p, bullets, table, chart, note."""

    kind: str
    content: object


def num(x: float, digits: int = 0, signed: bool = False) -> str:
    """Number with thousands separators; 'n/a' when missing."""
    return "n/a" if pd.isna(x) else f"{x:{'+' if signed else ''},.{digits}f}"


def pct(x: float, digits: int = 0, signed: bool = False) -> str:
    """Percentage; 'n/a' when missing."""
    return "n/a" if pd.isna(x) else f"{x:{'+' if signed else ''}.{digits}%}"


def hours(minutes: float, signed: bool = False) -> str:
    """Minutes shown as whole hours; 'n/a' when missing."""
    return "n/a" if pd.isna(minutes) else f"{minutes / 60:{'+' if signed else ''},.0f} h"


def minutes(x: float, signed: bool = False) -> str:
    """Minutes with one decimal; 'n/a' when missing."""
    return "n/a" if pd.isna(x) else f"{x:{'+' if signed else ''},.1f} min"


def table(df: pd.DataFrame, columns: dict[str, tuple[str, Callable[[object], str]]]) -> Block:
    """Table block: {source column: (header, formatter)}; values already formatted as text."""
    out = pd.DataFrame({header: df[col].map(fmt) for col, (header, fmt) in columns.items()})
    return Block("table", out.reset_index(drop=True))


def text(x: object) -> str:
    """Value as text; 'n/a' when missing."""
    return "n/a" if pd.isna(x) else str(x)


def chart(charts: Charts, name: str) -> list[Block]:
    """A chart block, or a note saying why it was skipped."""
    if name in charts.drawn:
        return [Block("chart", (name, charts.drawn[name][1]))]
    if name in charts.skipped:
        return [Block("note", f"Chart {name} not drawn: {charts.skipped[name]}.")]
    return []


def insight(claim: str, numbers: str, so_what: str, confidence: str) -> Block:
    """Insight format: claim, the numbers, the so-what, and confidence."""
    return Block("p", f"**{claim}** {numbers} *So what:* {so_what} *Confidence: {confidence}.*")
