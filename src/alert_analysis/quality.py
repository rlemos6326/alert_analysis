"""Collect data-quality findings (section 5).

`message` is structure only (file, sheet, row, cell, column, counts) and is logged.
`alerts` may hold alert keys; it is only written to the user-facing report, never logged.
"""

import logging
from dataclasses import dataclass, field

import pandas as pd

log = logging.getLogger(__name__)


@dataclass
class Finding:
    check: str
    message: str
    level: str = "warning"
    alerts: list[str] = field(default_factory=list)


@dataclass
class DataQuality:
    findings: list[Finding] = field(default_factory=list)
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)

    def add(self, check: str, message: str, level: str = "warning", alerts: list[str] | None = None) -> None:
        """Record a finding and log its structure-only message."""
        self.findings.append(Finding(check, message, level, sorted(alerts or [])))
        log.log(logging.WARNING if level == "warning" else logging.INFO, "[%s] %s", check, message)

    def to_frame(self) -> pd.DataFrame:
        """All findings as a table, alert keys joined with '; '."""
        rows = [{"check": f.check, "level": f.level, "message": f.message, "alerts": "; ".join(f.alerts)}
                for f in self.findings]
        return pd.DataFrame(rows, columns=["check", "level", "message", "alerts"])
