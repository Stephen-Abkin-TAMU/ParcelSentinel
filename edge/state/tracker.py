"""Event lifecycle state machine: IDLE -> ACTIVE -> (ended) -> IDLE.

Pure Python, no hardware and no clock of its own: callers feed it timestamped entries and call
check(now). An event starts on a trigger (motion, lid, package, keypad, camera person) and ends when
nothing has happened for `idle_end_s` AND the lid is closed, motion is idle and the latch is engaged,
or when it hits `max_event_s`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from edge.config import EventConfig
from edge.state.model import Entry, PhysicalState, TrackedEvent

TRIGGER_FOR_KIND = {
    "motion": "motion",
    "lid": "lid",
    "package": "package",
    "pin": "keypad",
    "delivery_key": "keypad",
    "camera": "camera",
}


def _is_trigger(e: Entry) -> bool:
    if e.kind == "motion":
        return e.value == "active"
    return e.kind in TRIGGER_FOR_KIND


class EventTracker:
    def __init__(
        self,
        cfg: EventConfig,
        initial: PhysicalState,
        new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self.cfg = cfg
        self.state = initial.copy()
        self.state.event_active = False
        self.active: TrackedEvent | None = None
        self.last_activity = 0.0
        self._new_id = new_id

    def on_entry(self, e: Entry) -> TrackedEvent | None:
        """Apply one entry. Returns the event if this entry started one."""
        started = None
        if self.active is None and _is_trigger(e):
            snapshot = self.state.copy()
            self.active = TrackedEvent(self._new_id(), e.t, TRIGGER_FOR_KIND[e.kind], snapshot)
            self.state.event_active = True
            started = self.active
        self.state.apply(e)
        if self.active is not None:
            self.active.entries.append(e)
            self.last_activity = e.t
        return started

    def note_activity(self, t: float) -> None:
        """Keypad presses that don't produce a log entry (digits) still keep the event open."""
        if self.active is not None:
            self.last_activity = max(self.last_activity, t)

    def check(self, now: float) -> TrackedEvent | None:
        """Return the finished event (and go idle) if the end condition holds at `now`."""
        ev = self.active
        if ev is None:
            return None
        quiet = now - self.last_activity >= self.cfg.idle_end_s
        settled = self.state.lid_closed and not self.state.motion and not self.state.latch_released
        if quiet and settled:
            ev.ended_by = "idle"
        elif now - ev.t_start >= self.cfg.max_event_s:
            ev.ended_by = "max_duration"
        else:
            return None
        ev.t_end = now
        ev.final = self.state.copy()
        self.active = None
        self.state.event_active = False
        return ev
