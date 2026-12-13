"""Shared chart style and helpers (section 11). Agg backend, bundled fonts, PNG at 150 dpi."""

import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.ticker import FuncFormatter, LogLocator, MaxNLocator, NullFormatter  # noqa: E402

from alert_analysis.wording import plural  # noqa: E402,F401

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
BLUE = "#2a78d6"     # single series, repair (MTTR)
ORANGE = "#eb6834"   # acknowledgement (MTTA), highlighted group
AQUA = "#1baf7a"     # third categorical slot (mix effect, third highlighted alert)
HIGH_COLOR = "#e34948"  # fixed for HIGH in every chart
LOW_COLOR = "#6250d6"   # fixed for LOW in every chart
LABEL_CHARS = 50
DPI = 150



@dataclass
class Charts:
    """Charts drawn (name -> path, title) and charts skipped (name -> reason)."""

    drawn: dict[str, tuple[Path, str]] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)


plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "text.color": INK,
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": AXIS, "axes.linewidth": 0.8, "axes.labelcolor": INK_2,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "grid.linestyle": "-",
    "axes.axisbelow": True, "xtick.color": MUTED, "ytick.color": MUTED,
    "xtick.labelcolor": INK_2, "ytick.labelcolor": INK_2, "legend.frameon": False,
    "lines.linewidth": 2, "lines.solid_capstyle": "round",
})


def truncate(text: str, limit: int = LABEL_CHARS) -> str:
    """Shorten a label to `limit` characters with an ellipsis."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def compact(value: float, _pos: object = None) -> str:
    """1,234 -> 1.2K; 1,234,567 -> 1.2M."""
    for size, suffix in ((1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"{value / size:.1f}".rstrip("0").rstrip(".") + suffix
    return f"{value:g}"


COMPACT = FuncFormatter(compact)
INTEGER = MaxNLocator(integer=True)


def new_figure(rows: int = 10, width: float = 8.0) -> tuple[Figure, Axes]:
    """Figure sized for `rows` horizontal bars (or a default plot)."""
    return plt.subplots(figsize=(width, max(3.2, 1.4 + 0.32 * rows)))


def finish(fig: Figure, ax: Axes, title: str, subtitle: str, path: Path, footer: str = "") -> Path:
    """Finding title and muted subtitle at the figure's left edge, optional footer key; save and close."""
    height = fig.get_figheight()
    title = textwrap.fill(title, width=int(fig.get_figwidth() * 9))
    lines = title.count("\n") + 1
    fig.text(0.015, 0.985, title, fontsize=12, fontweight="bold", color=INK, va="top", ha="left")
    fig.text(0.015, 0.985 - (0.06 + 0.24 * lines) / height, subtitle, fontsize=8.5, color=INK_2, va="top", ha="left")
    bottom = 0.0
    if footer:
        fig.text(0.015, 0.01, footer, fontsize=7.5, color=INK_2, va="bottom", ha="left", linespacing=1.5)
        bottom = (0.2 + 0.16 * footer.count("\n")) / fig.get_figheight()
    fig.tight_layout(rect=(0, bottom, 1, 1 - (0.38 + 0.24 * lines) / height))
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=DPI)
    plt.close(fig)
    return path


def plain_log(ax: Axes, axis: str) -> None:
    """Log scale with plain tick labels (1, 2, 5, 10, 20, 50 ...)."""
    target = ax.xaxis if axis == "x" else ax.yaxis
    (ax.set_xscale if axis == "x" else ax.set_yscale)("log")
    target.set_major_locator(LogLocator(base=10, subs=(1, 2, 5)))
    target.set_major_formatter(COMPACT)
    target.set_minor_formatter(NullFormatter())


def hbars(ax: Axes, labels: list[str], values: list[float], color: str = BLUE,
          fmt: str = "{:,.0f}", hatched: list[bool] | None = None) -> None:
    """Horizontal bars, largest on top, value at each tip, recessive x grid only."""
    y = range(len(values))[::-1]
    bars = ax.barh(list(y), values, height=0.6, color=color, edgecolor=SURFACE, linewidth=0)
    for bar, flag in zip(bars, hatched or []):
        if flag:
            bar.set_hatch("////")
            bar.set_edgecolor(SURFACE)
    ax.set_yticks(list(y), [truncate(t) for t in labels])
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    top = max(values) if len(values) else 0
    for yi, v in zip(y, values):
        ax.text(v + top * 0.01, yi, fmt.format(v), va="center", fontsize=8, color=INK_2)
    ax.set_xlim(0, top * 1.12 if top else 1)
    ax.xaxis.set_major_formatter(COMPACT)
