"""The analysis commands as plain functions (inspect, run, compare, patterns), shared by the CLI and the local platform.

They take explicit input paths, an output folder and a config, and return what was written. They do not touch
logging handlers or the terminal, so a long-running server can call them many times.
"""

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from alert_analysis.compare import build_comparison
from alert_analysis.compare_multi import build_multi
from alert_analysis.dashboard import write_dashboard
from alert_analysis.dashboard_multi import write_multi_dashboard
from alert_analysis.errors import ToolError
from alert_analysis.inspect_report import inspect_report
from alert_analysis.patterns import build_patterns
from alert_analysis.patterns_report import write_patterns
from alert_analysis.pipeline import Context, run_pipeline
from alert_analysis.quality import DataQuality


@dataclass
class JobResult:
    """What a job produced: the main files, the number of data-quality warnings (None when not applicable) and the text."""

    files: list[Path] = field(default_factory=list)
    warnings: int | None = None
    text: str = ""
    panel: pd.DataFrame | None = None


def count_warnings(dq: DataQuality) -> int:
    """Number of findings at warning level."""
    return sum(1 for finding in dq.findings if finding.level == "warning")


def inspect_job(inputs: list[Path], out: Path, config: dict) -> JobResult:
    """Structure-only report of the inputs, saved as inspect.txt."""
    text = inspect_report(inputs, config)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "inspect.txt"
    path.write_text(text, encoding="utf-8")
    return JobResult([path], None, text)


def run_job(inputs: list[Path], out: Path, config: dict, only: str | None = None) -> JobResult:
    """Full analysis with every chart and report in `out`."""
    out.mkdir(parents=True, exist_ok=True)
    ctx = run_pipeline(Context(inputs, out, config, only=only))
    return JobResult(sorted(p for p in out.rglob("*") if p.is_file()), count_warnings(ctx.dq), panel=ctx.panel)


def compare_job(inputs: list[Path], out: Path, config: dict, labels: list[str]) -> JobResult:
    """Two periods side by side, or three or more, as dashboard.html, .pdf and .xlsx."""
    if len(labels) < 2:
        raise ToolError("two or more period labels", f"{len(labels)} given", "choose at least two periods to compare")
    out.mkdir(parents=True, exist_ok=True)
    if len(labels) > 2:
        comp = build_multi(inputs, out, config, labels)
        return JobResult(write_multi_dashboard(comp, out), count_warnings(comp.ctx.dq))
    comp = build_comparison(inputs, out, config, labels[0], labels[1])
    return JobResult(write_dashboard(comp, out), count_warnings(comp.ctx.dq))


def patterns_job(inputs: list[Path], out: Path, config: dict, labels: list[str]) -> JobResult:
    """Correlations and patterns for one period, or for two or more periods compared consecutively."""
    if not labels:
        raise ToolError("at least one period label", "none given", "choose one or more periods")
    out.mkdir(parents=True, exist_ok=True)
    result = build_patterns(inputs, out, config, *labels)
    return JobResult(write_patterns(result, out), count_warnings(result.ctx.dq))
