"""Persistent, strictly ordered upload queue (SQLite). Survives reboots.

Only the head item (lowest id still pending) is ever attempted, so events reach the cloud in the
order they happened. A failed head is retried with exponential backoff; nothing behind it jumps
ahead. Items the server rejects as malformed are moved aside ("dead") so they cannot block the queue.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS uploads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL UNIQUE,
  record_json TEXT NOT NULL,
  media_json TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending',
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt REAL NOT NULL DEFAULT 0,
  last_error TEXT,
  created_at REAL NOT NULL,
  done_at REAL
);
CREATE INDEX IF NOT EXISTS uploads_pending ON uploads (state, id);
"""


@dataclass(frozen=True)
class QueueItem:
    id: int
    event_id: str
    record: dict
    media: list[tuple[str, str]]  # (name, local path)
    attempts: int
    next_attempt: float


class UploadQueue:
    def __init__(self, path: str | Path, backoff_min_s: float = 2.0, backoff_max_s: float = 300.0) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._lock = threading.Lock()
        self.backoff_min_s = backoff_min_s
        self.backoff_max_s = backoff_max_s
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.executescript(SCHEMA)

    def enqueue(self, record: dict, media: list[tuple[str, str]], now: float) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO uploads (event_id, record_json, media_json, created_at) VALUES (?, ?, ?, ?)",
                (record["event_id"], json.dumps(record), json.dumps(media), now),
            )

    def head(self) -> QueueItem | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, event_id, record_json, media_json, attempts, next_attempt FROM uploads "
                "WHERE state = 'pending' ORDER BY id LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return QueueItem(row[0], row[1], json.loads(row[2]), [tuple(m) for m in json.loads(row[3])], row[4], row[5])

    def backoff(self, attempts: int) -> float:
        return min(self.backoff_max_s, self.backoff_min_s * (2 ** max(attempts - 1, 0)))

    def mark_done(self, item_id: int, now: float) -> None:
        with self._lock:
            self._db.execute("UPDATE uploads SET state='done', done_at=?, last_error=NULL WHERE id=?", (now, item_id))

    def mark_retry(self, item_id: int, now: float, error: str) -> float:
        with self._lock:
            attempts = self._db.execute("SELECT attempts FROM uploads WHERE id=?", (item_id,)).fetchone()[0] + 1
            wait = self.backoff(attempts)
            self._db.execute(
                "UPDATE uploads SET attempts=?, next_attempt=?, last_error=? WHERE id=?",
                (attempts, now + wait, error[:500], item_id),
            )
        return wait

    def mark_dead(self, item_id: int, error: str) -> None:
        with self._lock:
            self._db.execute("UPDATE uploads SET state='dead', last_error=? WHERE id=?", (error[:500], item_id))

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute("SELECT state, COUNT(*) FROM uploads GROUP BY state").fetchall()
        return {"pending": 0, "done": 0, "dead": 0, **dict(rows)}

    def done_order(self) -> list[str]:
        with self._lock:
            rows = self._db.execute("SELECT event_id FROM uploads WHERE state='done' ORDER BY done_at, id").fetchall()
        return [r[0] for r in rows]

    def close(self) -> None:
        with self._lock:
            self._db.close()
