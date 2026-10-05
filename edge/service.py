"""The edge main loop: sensors + keypad -> state log -> access control + event tracker -> finalizer.

step() is cheap and never blocks on the network or ffmpeg; on the Pi it runs every ~20 ms.
"""

from __future__ import annotations

import logging
from concurrent.futures import Future

from edge.access import AccessController, Keypad, PinStore, build_access_controller
from edge.clock import Clock
from edge.config import EdgeConfig
from edge.hal.sensors import SensorPoller, Sensors
from edge.pipeline import EventFinalizer
from edge.state.model import Entry, PhysicalState
from edge.state.store import StateStore
from edge.state.tracker import EventTracker

log = logging.getLogger(__name__)


class InlineExecutor:
    """Runs submitted work immediately. Used in sim/tests so fake time stays deterministic."""

    def submit(self, fn, *args, **kwargs) -> Future:
        fut: Future = Future()
        try:
            fut.set_result(fn(*args, **kwargs))
        except Exception as exc:  # surface errors the same way a thread pool would
            fut.set_exception(exc)
        return fut


class EdgeService:
    def __init__(
        self,
        cfg: EdgeConfig,
        clock: Clock,
        sensors: Sensors,
        keypad: Keypad,
        pins: PinStore,
        store: StateStore,
        finalizer: EventFinalizer,
        executor,
        camera_trigger=None,
    ) -> None:
        self.cfg = cfg
        self.clock = clock
        self.keypad = keypad
        self.store = store
        self.finalizer = finalizer
        self.executor = executor
        self.camera_trigger = camera_trigger
        self.poller = SensorPoller(sensors, cfg.gpio.debounce_s)
        r = self.poller.stable
        initial = PhysicalState(package_present=r.package_present, lid_closed=r.lid_closed, motion=r.motion)
        store.init_state(initial, clock.now())
        self.tracker = EventTracker(cfg.event, initial)
        # The delivery key checks the debounced package sensor, never the model or the cloud.
        self.access: AccessController = build_access_controller(
            cfg, pins, lambda: self.tracker.state.package_present, self._emit
        )
        self.pending: list[Future] = []

    def _emit(self, e: Entry) -> None:
        self.store.record(e)
        if self.tracker.on_entry(e) is not None:
            self.store.set_event_active(True, e.t)
            log.info("event started (trigger %s)", e.kind)

    def step(self) -> None:
        now = self.clock.now()
        for e in self.poller.poll(now):
            self._emit(e)
        for key in self.keypad.poll(now):
            self.tracker.note_activity(now)
            self.access.handle_key(key, now)
        self.access.update(now)
        if self.camera_trigger is not None:
            for e in self.camera_trigger.poll(now):
                self._emit(e)
        ev = self.tracker.check(now)
        if ev is not None:
            self.store.set_event_active(False, now)
            fut = self.executor.submit(self.finalizer.finalize, ev)
            fut.add_done_callback(_log_failure)
            self.pending.append(fut)
            self.pending = [f for f in self.pending if not f.done()]

    def close(self) -> None:
        self.access.close()
        self.keypad.close()


def _log_failure(fut: Future) -> None:
    exc = fut.exception()
    if exc is not None:
        log.error("event finalization failed: %r", exc)
