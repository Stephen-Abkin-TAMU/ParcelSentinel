"""Drains the upload queue in order: media first, then the event record (the Worker is idempotent)."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from edge.clock import Clock
from edge.uplink.client import CloudClient, PermanentUploadError
from edge.uplink.queue import UploadQueue

log = logging.getLogger(__name__)


class Uploader:
    def __init__(self, queue: UploadQueue, client: CloudClient | None) -> None:
        self.queue = queue
        self.client = client

    def step(self, now: float) -> bool:
        """Try the head item once if it is due. Returns True if an item was uploaded."""
        if self.client is None:
            return False
        item = self.queue.head()
        if item is None or item.next_attempt > now:
            return False
        try:
            for name, path in item.media:
                if Path(path).exists():
                    self.client.upload_media(item.event_id, name, path)
                else:
                    log.warning("event %s: local media %s missing, skipping", item.event_id, name)
            self.client.post_event(item.record)
        except PermanentUploadError as exc:
            log.error("event %s rejected permanently, moved aside: %s", item.event_id, exc)
            self.queue.mark_dead(item.id, str(exc))
            return False
        except Exception as exc:
            wait = self.queue.mark_retry(item.id, now, f"{type(exc).__name__}: {exc}")
            log.info("upload of %s failed (%s), retry in %.0fs", item.event_id, type(exc).__name__, wait)
            return False
        self.queue.mark_done(item.id, now)
        log.info("uploaded event %s", item.event_id)
        return True

    def drain(self, now: float, limit: int = 1000) -> int:
        n = 0
        while n < limit and self.step(now):
            n += 1
        return n

    def run(self, clock: Clock, stop: threading.Event, idle_s: float = 1.0) -> None:
        while not stop.is_set():
            if not self.step(clock.now()):
                stop.wait(idle_s)
