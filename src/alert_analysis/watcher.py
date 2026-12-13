"""Folder watcher for the local platform (section 21): polls the input folder and reports new, changed and missing files.

Polling uses only the standard library, so it needs no extra package and behaves the same on every machine.
A file counts as settled once its size and modification time have not changed for `settle_seconds`, which avoids
reading a workbook that is still being copied. Files are only ever opened read-only, to hash them.
"""

import hashlib
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from alert_analysis.periods import parse_name
from alert_analysis.schema import SIDE_FILES
from alert_analysis.store import Store

log = logging.getLogger(__name__)
CHUNK = 1 << 20
TRACKED_SIDE_FILES = SIDE_FILES - {"SYNTHETIC_DATA.txt"}  # aliases, interventions, periods and family overrides change the result


@dataclass(frozen=True)
class FileEvent:
    """One change in the input folder."""

    name: str
    event: str  # new | changed | returned | missing
    period_label: str | None


def hash_file(path: Path) -> str:
    """SHA-256 of the file contents, read in chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class FolderScanner:
    """Compares the input folder with the store on every `scan`."""

    def __init__(self, folder: Path, store: Store, config: dict, settle_seconds: float) -> None:
        self.folder, self.store, self.settle = folder, store, settle_seconds
        self.prefix, self.fiscal = config["file_prefix"], config["fiscal_year_start_month"]
        self._signature: dict[str, tuple[int, int]] = {}  # name -> (size, mtime_ns) last seen
        self._stable_since: dict[str, float] = {}
        self._recorded: dict[str, tuple[int, int]] = {}   # name -> signature already hashed and stored
        self.unrecognised: list[str] = []                 # right prefix and extension, but the period could not be parsed

    def _candidates(self) -> dict[str, tuple[str | None, str | None]]:
        """Workbooks and tracked side files in the folder, with their period label and granularity."""
        found: dict[str, tuple[str | None, str | None]] = {}
        self.unrecognised = []
        for path in sorted(self.folder.iterdir()):
            if not path.is_file() or path.name.startswith("."):
                continue
            if path.name in TRACKED_SIDE_FILES:
                found[path.name] = (None, None)
                continue
            parsed = parse_name(path.name, self.prefix, self.fiscal)
            if parsed is None:
                continue
            if parsed.period is None:
                self.unrecognised.append(path.name)
                continue
            found[path.name] = (parsed.period.label, parsed.period.granularity)
        return found

    def scan(self, now: float | None = None) -> list[FileEvent]:
        """One pass over the folder; returns the changes found among settled files."""
        now = time.monotonic() if now is None else now
        found = self._candidates()
        events: list[FileEvent] = []
        for name, (label, granularity) in found.items():
            try:
                stat = (self.folder / name).stat()
            except OSError:
                continue
            signature = (stat.st_size, stat.st_mtime_ns)
            if self._signature.get(name) != signature:
                self._signature[name], self._stable_since[name] = signature, now
                continue
            if now - self._stable_since[name] < self.settle or self._recorded.get(name) == signature:
                continue
            try:
                digest = hash_file(self.folder / name)
            except OSError:
                continue  # locked or removed while reading; the next scan tries again
            self._recorded[name] = signature
            event = self.store.record_file(name, digest, stat.st_size, label, granularity)
            if event != "unchanged":
                events.append(FileEvent(name, event, label))
        for row in self.store.files(present_only=True):
            if row["name"] not in found and self.store.mark_missing(row["name"]):
                self._signature.pop(row["name"], None)
                self._stable_since.pop(row["name"], None)
                self._recorded.pop(row["name"], None)
                events.append(FileEvent(row["name"], "missing", row["period_label"]))
        return events


def watch(scanner: FolderScanner, on_events: Callable[[list[FileEvent]], None], stop: threading.Event,
          poll_seconds: float) -> None:
    """Scan until `stop` is set, passing each non-empty batch of events to `on_events`."""
    while not stop.is_set():
        try:
            events = scanner.scan()
            if events:
                on_events(events)
        except Exception as error:  # keep watching; the type only, never the message (section 20.3)
            log.error("Watcher pass failed (%s); details withheld", type(error).__name__)
        stop.wait(poll_seconds)
