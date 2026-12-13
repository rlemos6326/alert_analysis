"""SQLite store for the local platform (section 21): file versions, the run queue and run history.

File and run tables hold structure only: file names, hashes, period labels, statuses, timings, counts and output
folder names. The `alerts` table is the one exception: it holds alert text and per-period numbers so the UI can search
across periods. It lives in the store folder, which must be outside the project (section 20.2). The connection is shared between the watcher, the worker and the API
thread, so every call takes one lock.
"""

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

DB_NAME = "alert_store.sqlite"
RUN_KINDS = ("inspect", "run", "compare", "patterns")
SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    name TEXT PRIMARY KEY, sha256 TEXT NOT NULL, size INTEGER NOT NULL, period_label TEXT, granularity TEXT,
    status TEXT NOT NULL, first_seen TEXT NOT NULL, last_changed TEXT NOT NULL, last_seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS file_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, sha256 TEXT, event TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, args TEXT NOT NULL, trigger TEXT NOT NULL,
    status TEXT NOT NULL, queued_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, out_dir TEXT,
    warning_count INTEGER, message TEXT);
CREATE TABLE IF NOT EXISTS alerts (
    period_label TEXT NOT NULL, period_start TEXT NOT NULL, days INTEGER NOT NULL, alert_key TEXT NOT NULL,
    description TEXT, frequency_count REAL, count_per_30d REAL, high REAL, low REAL, mean_mtta_minutes REAL,
    mean_mttr_minutes REAL, burden_mttr_min REAL, run_id INTEGER, PRIMARY KEY (period_label, alert_key));
CREATE TABLE IF NOT EXISTS users (
    name TEXT PRIMARY KEY, password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS runs_status ON runs (status, id);
"""


def utc_now() -> str:
    """Current time as an ISO string in UTC."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    """Thread-safe wrapper around the SQLite file."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / DB_NAME
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.executescript(SCHEMA)
            self._db.commit()

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            self._db.close()

    def _rows(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, params).fetchall()]

    def _write(self, sql: str, params: tuple = ()) -> int:
        with self._lock:
            cursor = self._db.execute(sql, params)
            self._db.commit()
            return cursor.lastrowid or 0

    # files

    def record_file(self, name: str, sha256: str, size: int, period_label: str | None, granularity: str | None,
                    now: str | None = None) -> str:
        """Record the file as seen. Returns "new", "changed", "returned" (reappeared unchanged) or "unchanged"."""
        now = now or utc_now()
        with self._lock:
            row = self._db.execute("SELECT sha256, status FROM files WHERE name = ?", (name,)).fetchone()
            if row is None:
                event = "new"
                self._db.execute("INSERT INTO files VALUES (?, ?, ?, ?, ?, 'present', ?, ?, ?)",
                                 (name, sha256, size, period_label, granularity, now, now, now))
            elif row["sha256"] != sha256:
                event = "changed"
                self._db.execute("UPDATE files SET sha256=?, size=?, period_label=?, granularity=?, status='present', "
                                 "last_changed=?, last_seen=? WHERE name=?", (sha256, size, period_label, granularity, now, now, name))
            else:
                event = "returned" if row["status"] != "present" else "unchanged"
                self._db.execute("UPDATE files SET status='present', last_seen=? WHERE name=?", (now, name))
            if event != "unchanged":
                self._db.execute("INSERT INTO file_events (name, sha256, event, at) VALUES (?, ?, ?, ?)",
                                 (name, sha256, event, now))
            self._db.commit()
        return event

    def mark_missing(self, name: str, now: str | None = None) -> bool:
        """Mark a file that disappeared from the folder. True if it was present before."""
        now = now or utc_now()
        with self._lock:
            row = self._db.execute("SELECT sha256, status FROM files WHERE name = ?", (name,)).fetchone()
            if row is None or row["status"] == "missing":
                return False
            self._db.execute("UPDATE files SET status='missing' WHERE name=?", (name,))
            self._db.execute("INSERT INTO file_events (name, sha256, event, at) VALUES (?, ?, 'missing', ?)",
                             (name, row["sha256"], now))
            self._db.commit()
        return True

    def files(self, present_only: bool = False) -> list[dict]:
        """All known files, ordered by name."""
        where = "WHERE status = 'present' " if present_only else ""
        return self._rows(f"SELECT * FROM files {where}ORDER BY name")

    def file_events(self, limit: int = 100) -> list[dict]:
        """Most recent file events first."""
        return self._rows("SELECT * FROM file_events ORDER BY id DESC LIMIT ?", (limit,))

    # runs

    def enqueue_run(self, kind: str, args: dict, trigger: str, now: str | None = None) -> int | None:
        """Queue a run. Returns its id, or None when an identical run is already waiting."""
        if kind not in RUN_KINDS:
            raise ValueError(f"unknown run kind: {kind}")
        payload = json.dumps(args, sort_keys=True)
        with self._lock:
            waiting = self._db.execute("SELECT id FROM runs WHERE status='queued' AND kind=? AND args=?",
                                       (kind, payload)).fetchone()
            if waiting is not None:
                return None
            return self._write("INSERT INTO runs (kind, args, trigger, status, queued_at) VALUES (?, ?, ?, 'queued', ?)",
                               (kind, payload, trigger, now or utc_now()))

    def next_queued(self) -> dict | None:
        """The oldest queued run, or None."""
        rows = self._rows("SELECT * FROM runs WHERE status='queued' ORDER BY id LIMIT 1")
        return self._decode(rows[0]) if rows else None

    def start_run(self, run_id: int, now: str | None = None) -> None:
        """Mark a queued run as running."""
        self._write("UPDATE runs SET status='running', started_at=? WHERE id=?", (now or utc_now(), run_id))

    def finish_run(self, run_id: int, ok: bool, out_dir: str | None, warning_count: int | None, message: str,
                   now: str | None = None) -> None:
        """Record the outcome. The message must carry structure only (section 20.3)."""
        self._write("UPDATE runs SET status=?, finished_at=?, out_dir=?, warning_count=?, message=? WHERE id=?",
                    ("succeeded" if ok else "failed", now or utc_now(), out_dir, warning_count, message, run_id))

    def skip_run(self, run_id: int, message: str, now: str | None = None) -> None:
        """Mark a queued run as skipped without running it."""
        self._write("UPDATE runs SET status='skipped', finished_at=?, message=? WHERE id=?", (now or utc_now(), message, run_id))

    def batch_runs(self, trigger: str) -> list[dict]:
        """Runs queued by the same trigger, oldest first."""
        return [self._decode(r) for r in self._rows("SELECT * FROM runs WHERE trigger = ? ORDER BY id", (trigger,))]

    def recover_interrupted(self, now: str | None = None) -> int:
        """After a crash or a stop, runs left "running" are marked interrupted. Returns how many."""
        with self._lock:
            cursor = self._db.execute("UPDATE runs SET status='interrupted', finished_at=?, message='server stopped during the run' "
                                      "WHERE status='running'", (now or utc_now(),))
            self._db.commit()
            return cursor.rowcount

    def runs(self, limit: int = 50, kind: str | None = None) -> list[dict]:
        """Most recent runs first."""
        where, params = ("WHERE kind = ? ", (kind, limit)) if kind else ("", (limit,))
        return [self._decode(r) for r in self._rows(f"SELECT * FROM runs {where}ORDER BY id DESC LIMIT ?", params)]

    def run(self, run_id: int) -> dict | None:
        """One run by id."""
        rows = self._rows("SELECT * FROM runs WHERE id = ?", (run_id,))
        return self._decode(rows[0]) if rows else None

    # alerts (from the latest successful full run)

    def replace_alerts(self, panel: pd.DataFrame, run_id: int) -> int:
        """Replace the stored alert rows with the panel of a full run. Returns the number of rows."""
        columns = ["period_label", "period_start", "days", "alert_key", "alert_description", "frequency_count",
                   "count_per_30d", "high", "low", "mean_mtta_minutes", "mean_mttr_minutes", "burden_mttr_min"]
        frame = panel[columns].copy()
        frame["period_start"] = frame["period_start"].astype(str).str[:10]
        frame["run_id"] = run_id
        rows = [tuple(None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in record)
                for record in frame.itertuples(index=False, name=None)]
        with self._lock:
            self._db.execute("DELETE FROM alerts")
            self._db.executemany("INSERT INTO alerts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
            self._db.commit()
        return len(rows)

    def alert_periods(self) -> list[dict]:
        """Periods present in the stored alert rows, oldest first."""
        return self._rows("SELECT period_label, MIN(period_start) AS period_start, MAX(days) AS days, "
                          "SUM(frequency_count) AS total_alerts, SUM(high) AS high, SUM(low) AS low "
                          "FROM alerts GROUP BY period_label ORDER BY period_start, period_label")

    def alert_summaries(self, query: str = "", period: str | None = None) -> list[dict]:
        """One row per alert across periods: totals, latest values and a weighted MTTR. Sorting is left to the caller."""
        like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where, params = "WHERE (alert_key LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\')", [like, like]
        if period:
            where += " AND period_label = ?"
            params.append(period)
        rows = self._rows(f"SELECT * FROM alerts {where} ORDER BY period_start, period_label", tuple(params))
        grouped: dict[str, list[dict]] = {}
        for row in rows:
            grouped.setdefault(row["alert_key"], []).append(row)
        out = []
        for key, items in grouped.items():
            present = [r for r in items if (r["frequency_count"] or 0) > 0]
            total = sum(r["frequency_count"] or 0 for r in items)
            weighted = [(r["frequency_count"], r["mean_mttr_minutes"]) for r in present if r["mean_mttr_minutes"] is not None]
            mttr_weight = sum(w for w, _ in weighted)
            out.append({"alert_key": key, "description": items[-1]["description"], "periods_present": len(present),
                        "periods_total": len(items), "total_count": total, "latest_period": items[-1]["period_label"],
                        "latest_count": items[-1]["frequency_count"], "high": sum(r["high"] or 0 for r in items),
                        "low": sum(r["low"] or 0 for r in items),
                        "weighted_mttr_minutes": sum(w * v for w, v in weighted) / mttr_weight if mttr_weight else None,
                        "burden_mttr_min": sum(r["burden_mttr_min"] or 0 for r in items)})
        return out

    def alert_series(self, alert_key: str) -> list[dict]:
        """Every stored period row of one alert, oldest first."""
        return self._rows("SELECT * FROM alerts WHERE alert_key = ? ORDER BY period_start, period_label", (alert_key,))

    # users (network sharing only; passwords are stored as salted scrypt hashes, never in clear)

    def set_user(self, name: str, password_hash: str) -> bool:
        """Create the user or replace their password hash. Returns True when the user is new."""
        with self._lock:
            existed = self._db.execute("SELECT 1 FROM users WHERE name = ?", (name,)).fetchone() is not None
            self._db.execute("INSERT OR REPLACE INTO users VALUES (?, ?, COALESCE((SELECT created_at FROM users WHERE name = ?), ?))",
                             (name, password_hash, name, utc_now()))
            self._db.commit()
        return not existed

    def remove_user(self, name: str) -> bool:
        """Delete the user. Returns False if there was no such user."""
        with self._lock:
            cursor = self._db.execute("DELETE FROM users WHERE name = ?", (name,))
            self._db.commit()
            return cursor.rowcount > 0

    def user_hash(self, name: str) -> str | None:
        """The stored password hash of a user, or None."""
        rows = self._rows("SELECT password_hash FROM users WHERE name = ?", (name,))
        return rows[0]["password_hash"] if rows else None

    def users(self) -> list[dict]:
        """User names and creation times (no hashes)."""
        return self._rows("SELECT name, created_at FROM users ORDER BY name")

    @staticmethod
    def _decode(row: dict) -> dict:
        return {**row, "args": json.loads(row["args"])}
