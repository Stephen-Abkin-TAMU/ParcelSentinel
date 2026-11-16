"""Bounded, asynchronous local event recording. No network or lock authority."""
from __future__ import annotations

import json
import logging
import queue
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone

log = logging.getLogger("parcelsentinel.journal")
FIELDS = {
    "access_granted": ("purpose",), "access_denied": ("reason",),
    "unlock_result": ("confirmed", "duration_s"),
    "door_opened": (), "door_closed": (),
    "package_placed": ("weight_g",), "package_removed": ("weight_g",),
    "latch_unlocked": (), "latch_locked": (),
    "tamper_detected": (), "tamper_cleared": (),
    "link_lost": (), "link_restored": (),
}


class EventJournal:
    def __init__(self, path, *, max_events=100000, queue_size=1024):
        self.path = str(path)
        self.max_events = max_events
        self.boot_id = uuid.uuid4().hex
        self.sequence = 0
        self.dropped = 0
        self._closed = False
        self._queue = queue.Queue(maxsize=queue_size)
        self._stop = threading.Event()
        # Validate storage at startup, before starting a background thread.
        with sqlite3.connect(self.path, timeout=0.1) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS device_events (
                event_id TEXT PRIMARY KEY, boot_id TEXT NOT NULL,
                sequence INTEGER NOT NULL, occurred_at TEXT NOT NULL,
                monotonic_s REAL NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL,
                schema_version INTEGER NOT NULL DEFAULT 1)''')
        self._thread = threading.Thread(target=self._write, daemon=True)
        self._thread.start()

    def record(self, kind, data=None, *, timestamp=None):
        if kind not in FIELDS or self._closed:
            return  # PIN_ENTERED and all unrecognized events are excluded.
        self.sequence += 1
        data = data or {}
        safe = {key: data[key] for key in FIELDS[kind] if key in data}
        item = (uuid.uuid4().hex, self.boot_id, self.sequence,
                datetime.fromtimestamp(time.time() if timestamp is None else timestamp,
                                       timezone.utc).isoformat(),
                time.monotonic(), kind, json.dumps(safe, allow_nan=False))
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            self._lost("queue full")

    def _lost(self, reason):
        self.dropped += 1
        if self.dropped == 1 or self.dropped % 100 == 0:
            log.error("Event recording degraded: %s; lost records=%d", reason, self.dropped)

    def _write(self):
        try:
            db = sqlite3.connect(self.path, timeout=0.1)
        except sqlite3.Error:
            self._lost("database unavailable")
            return
        try:
            while not self._stop.is_set() or not self._queue.empty():
                try:
                    item = self._queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                try:
                    with db:
                        count = db.execute("SELECT count(*) FROM device_events").fetchone()[0]
                        if count >= self.max_events:
                            self._lost("journal capacity reached")
                        else:
                            db.execute("INSERT INTO device_events VALUES (?,?,?,?,?,?,?,1)", item)
                except sqlite3.Error:
                    self._lost("database write failed")
                finally:
                    self._queue.task_done()
        finally:
            db.close()

    def close(self):
        self._closed = True
        self._stop.set()
        self._thread.join(timeout=3)
        if self._thread.is_alive():
            log.error("Journal shutdown timed out; queued records may be lost")
