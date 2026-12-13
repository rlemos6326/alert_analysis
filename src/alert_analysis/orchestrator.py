"""Orchestrator for the local platform (section 21): turns file changes into queued runs and executes them in-process.

For every run it assembles a throwaway workspace folder of symlinks to the watched workbooks (never copies or
modifies them), where the three monthly files of a complete quarter are replaced by one combined quarterly workbook
so months and quarters never overlap. Jobs run one at a time on a worker thread and call the same functions as the
CLI. Nothing here starts a subprocess or touches the network.
"""

import logging
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path

from alert_analysis.combine import combine_months, write_quarter
from alert_analysis.errors import ToolError, describe_error
from alert_analysis.jobs import JobResult, compare_job, inspect_job, patterns_job, run_job
from alert_analysis.paths import check_paths
from alert_analysis.periods import PeriodInfo, parse_name, quarter_period
from alert_analysis.store import RUN_KINDS, Store, utc_now
from alert_analysis.watcher import TRACKED_SIDE_FILES, FileEvent

log = logging.getLogger(__name__)
REPORTS, WORKSPACE = "reports", "workspace"


@dataclass
class AnalysisSet:
    """The workbooks one run analyzes, derived from the files currently in the watched folder."""

    kept: list[tuple[str, PeriodInfo]] = field(default_factory=list)            # passed through unchanged
    combined: list[tuple[PeriodInfo, list[str]]] = field(default_factory=list)  # quarter built from three monthly files
    superseded: list[str] = field(default_factory=list)                         # months left out because a quarterly file exists
    side_files: list[str] = field(default_factory=list)

    @property
    def periods(self) -> list[PeriodInfo]:
        """Every period the run will see, in date order."""
        return sorted([p for _, p in self.kept] + [q for q, _ in self.combined], key=lambda p: p.start)

    @property
    def labels(self) -> list[str]:
        """Period labels in date order."""
        return [p.label for p in self.periods]


def _quarter_of(month: PeriodInfo, fiscal_start: int) -> PeriodInfo | None:
    for year in (month.start.year - 1, month.start.year):
        for number in range(1, 5):
            candidate = quarter_period(year, number, fiscal_start)
            if candidate.start <= month.start <= candidate.end:
                return candidate
    return None


def build_analysis_set(rows: list[dict], config: dict) -> AnalysisSet:
    """Decide which files each run uses: quarters as they are, complete month triples combined, other months as months."""
    prefix, fiscal = config["file_prefix"], config["fiscal_year_start_month"]
    result, months = AnalysisSet(), {}
    for row in rows:
        name = row["name"]
        if name in TRACKED_SIDE_FILES:
            result.side_files.append(name)
            continue
        parsed = parse_name(name, prefix, fiscal)
        if parsed is None or parsed.period is None:
            continue
        period = parsed.period
        if period.granularity == "quarter":
            result.kept.append((name, period))
        else:
            months.setdefault(_quarter_of(period, fiscal), []).append((name, period))
    have_quarter = {p.label for _, p in result.kept}
    for quarter, members in months.items():
        names = sorted(n for n, _ in members)
        if quarter is not None and quarter.label in have_quarter:
            result.superseded += names
        elif quarter is not None and len(members) == 3 and len({p.label for _, p in members}) == 3:
            result.combined.append((quarter, names))
        else:
            result.kept += members
    result.kept.sort(key=lambda item: (item[1].start, item[0]))
    result.combined.sort(key=lambda item: item[0].start)
    return result


def build_workspace(aset: AnalysisSet, watch_dir: Path, workspace: Path, config: dict) -> Path:
    """A fresh folder holding symlinks to the kept files and side files, plus the combined quarterly workbooks."""
    workspace.mkdir(parents=True)
    for name in [n for n, _ in aset.kept] + aset.side_files:
        (workspace / name).symlink_to((watch_dir / name).resolve())
    for _, names in aset.combined:
        quarter, tables, _ = combine_months([watch_dir / n for n in names], config)
        write_quarter(quarter, tables, config, workspace)
    return workspace


class _ThreadLog(logging.Filter):
    """Pass only the records of one thread, so a run's log never mixes with the API thread's."""

    def __init__(self, ident: int) -> None:
        super().__init__()
        self.ident = ident

    def filter(self, record: logging.LogRecord) -> bool:
        return record.thread == self.ident


class Orchestrator:
    """Plans runs from file events and executes queued runs one at a time."""

    def __init__(self, store: Store, watch_dir: Path, root: Path, config: dict) -> None:
        self.store, self.watch_dir, self.root, self.config = store, watch_dir, root, config
        self.compare_last = int(config["watch"]["compare_last"])

    def analysis_set(self) -> AnalysisSet:
        """The analysis set for the files the store currently holds as present."""
        return build_analysis_set(self.store.files(present_only=True), self.config)

    def plan(self, events: list[FileEvent]) -> list[int]:
        """Queue inspect, run, compare (latest periods) and patterns (latest period) after a batch of file changes."""
        labels = self.analysis_set().labels
        if not events or not labels:
            return []
        trigger = f"files:{utc_now()}"
        wanted = [("inspect", {}), ("run", {})]
        if len(labels) >= 2:
            wanted.append(("compare", {"labels": labels[-self.compare_last:]}))
        wanted.append(("patterns", {"labels": [labels[-1]]}))
        queued = [self.store.enqueue_run(kind, args, trigger) for kind, args in wanted]
        return [run_id for run_id in queued if run_id is not None]

    def enqueue_manual(self, kind: str, labels: list[str] | None = None) -> int | None:
        """Queue a run the user asked for; the labels must be periods in the current analysis set."""
        labels = labels or []
        if kind not in RUN_KINDS:
            raise ToolError(f"a run kind from {list(RUN_KINDS)}", f"'{kind}'", "choose one of the listed kinds")
        known = self.analysis_set().labels
        unknown = [label for label in labels if label not in known]
        if unknown:
            raise ToolError("period labels present in the watched folder", f"unknown: {unknown}", f"available: {known}")
        if kind == "compare" and len(labels) < 2:
            raise ToolError("compare with two or more periods", f"{len(labels)} given", "choose at least two periods")
        if kind == "patterns" and not labels:
            raise ToolError("patterns with at least one period", "none given", "choose one or more periods")
        return self.store.enqueue_run(kind, {"labels": labels} if labels else {}, f"manual:{utc_now()}")

    def work_once(self) -> bool:
        """Run the oldest queued run, if any. Returns True when one was processed."""
        run = self.store.next_queued()
        if run is None:
            return False
        if run["kind"] != "inspect" and any(r["kind"] == "inspect" and r["status"] == "failed"
                                            for r in self.store.batch_runs(run["trigger"])):
            self.store.skip_run(run["id"], "skipped: inspect failed for the same set of files")
            return True
        self.store.start_run(run["id"])
        out_name = f"{run['id']:04d}-{run['kind']}" + "".join(f"-{label}" for label in run["args"].get("labels", []))
        out = self.root / REPORTS / out_name
        workspace = self.root / WORKSPACE / f"run-{run['id']}"
        handler = None
        root_logger, level = logging.getLogger(), logging.getLogger().level
        try:
            out.mkdir(parents=True)
            handler = logging.FileHandler(out / "run_log.txt", mode="w", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
            handler.addFilter(_ThreadLog(threading.get_ident()))
            root_logger.addHandler(handler)
            if level == logging.NOTSET or level > logging.INFO:
                root_logger.setLevel(logging.INFO)
            result = self._execute(run, out, workspace)
            if run["kind"] == "run" and result.panel is not None and not run["args"].get("only"):
                self.store.replace_alerts(result.panel, run["id"])
            self.store.finish_run(run["id"], True, out_name, result.warnings, f"{len(result.files)} files written")
        except Exception as error:  # structure only: describe_error never includes cell text
            log.error("Run %s failed: %s", run["id"], describe_error(error))
            self.store.finish_run(run["id"], False, out_name if out.exists() else None, None, describe_error(error))
        finally:
            if handler is not None:
                root_logger.removeHandler(handler)
                handler.close()
            root_logger.setLevel(level)
            shutil.rmtree(workspace, ignore_errors=True)
        return True

    def _execute(self, run: dict, out: Path, workspace: Path) -> JobResult:
        aset = self.analysis_set()
        if not aset.labels:
            raise ToolError("at least one workbook in the watched folder", "no recognised workbooks", "add a workbook and wait for the scan")
        check_paths([workspace], out)
        build_workspace(aset, self.watch_dir, workspace, self.config)
        inputs, labels = [workspace], run["args"].get("labels", [])
        log.info("Run %s (%s): %d periods in the analysis set, %d quarter(s) combined from months, %d month file(s) superseded",
                 run["id"], run["kind"], len(aset.labels), len(aset.combined), len(aset.superseded))
        if run["kind"] == "inspect":
            return inspect_job(inputs, out, self.config)
        if run["kind"] == "run":
            return run_job(inputs, out, self.config)
        if run["kind"] == "compare":
            return compare_job(inputs, out, self.config, labels)
        return patterns_job(inputs, out, self.config, labels)

    def work(self, stop: threading.Event, idle_seconds: float = 1.0) -> None:
        """Process queued runs until `stop` is set."""
        while not stop.is_set():
            try:
                if self.work_once():
                    continue
            except Exception as error:
                log.error("Worker pass failed (%s); details withheld", type(error).__name__)
            stop.wait(idle_seconds)
