"""Local SQLite store: the source of truth for physical state, plus the local event log.

Every state change is appended to state_log with its timestamp. Works with no network.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from edge.state.model import Entry, PhysicalState

SCHEMA = """
CREATE TABLE IF NOT EXISTS current_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  package_present INTEGER NOT NULL,
  lid_closed INTEGER NOT NULL,
  motion INTEGER NOT NULL,
  latch_released INTEGER NOT NULL,
  last_pin_result TEXT,
  event_active INTEGER NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS state_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  t REAL NOT NULL,
  kind TEXT NOT NULL,
  value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS state_log_t ON state_log (t);
CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY,
  t_start REAL NOT NULL,
  t_end REAL NOT NULL,
  event_class TEXT NOT NULL,
  record_json TEXT NOT NULL
);
"""


class StateStore:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)

    def init_state(self, state: PhysicalState, t: float) -> None:
        """Set the current row from a fresh sensor read at startup (sensors win over the old row)."""
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO current_state VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(state.package_present),
                    int(state.lid_closed),
                    int(state.motion),
                    int(state.latch_released),
                    state.last_pin_result,
                    int(state.event_active),
                    t,
                ),
            )

    def current(self) -> PhysicalState:
        with self._lock:
            row = self._db.execute(
                "SELECT package_present, lid_closed, motion, latch_released, last_pin_result, event_active "
                "FROM current_state WHERE id = 1"
            ).fetchone()
        if row is None:
            return PhysicalState()
        return PhysicalState(bool(row[0]), bool(row[1]), bool(row[2]), bool(row[3]), row[4], bool(row[5]))

    def record(self, e: Entry) -> None:
        state = self.current()
        state.apply(e)
        with self._lock:
            self._db.execute("INSERT INTO state_log (t, kind, value) VALUES (?, ?, ?)", (e.t, e.kind, e.value))
            self._db.execute(
                "UPDATE current_state SET package_present=?, lid_closed=?, motion=?, latch_released=?, "
                "last_pin_result=?, updated_at=? WHERE id = 1",
                (
                    int(state.package_present),
                    int(state.lid_closed),
                    int(state.motion),
                    int(state.latch_released),
                    state.last_pin_result,
                    e.t,
                ),
            )

    def set_event_active(self, active: bool, t: float) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE current_state SET event_active=?, updated_at=? WHERE id = 1", (int(active), t)
            )

    def log_between(self, t0: float, t1: float) -> list[Entry]:
        with self._lock:
            rows = self._db.execute(
                "SELECT t, kind, value FROM state_log WHERE t >= ? AND t <= ? ORDER BY id", (t0, t1)
            ).fetchall()
        return [Entry(*r) for r in rows]

    def save_event(self, record: dict) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?, ?)",
                (
                    record["event_id"],
                    record["t_start"],
                    record["t_end"],
                    record["event_class"],
                    json.dumps(record),
                ),
            )

    def recent_events(self, limit: int = 20) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT record_json FROM events ORDER BY t_start DESC LIMIT ?", (limit,)
            ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._db.close()
