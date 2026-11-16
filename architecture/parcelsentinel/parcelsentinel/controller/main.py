"""ParcelSentinel controller daemon (entry point for the systemd service).

Runs the event loop: the HAL turns ESP32 reports into Events, and
controller.app.Controller handles them (PIN authentication, alarms; the
temporal state machine plugs in there). The latch is always left locked on
exit, and the ESP32 heartbeat is handled inside the HAL.

PARCELSENTINEL_DEMO=1 (mock HAL only) uses an in-memory credential store with
fixed demo PINs and plays a delivery + retrieval scenario that types them.
"""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from pathlib import Path

from auth import CredentialStore
from controller.app import Controller
from controller.journal import EventJournal
from hal import create_hal

log = logging.getLogger("parcelsentinel")

DEMO_DELIVERY_PIN = "246810"
DEMO_RETRIEVAL_PIN = "135790"


def main() -> int:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = threading.Event()

    def on_signal(signum, _frame):
        log.info("signal %s received, shutting down", signal.Signals(signum).name)
        stop.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    hal = create_hal()
    demo = bool(os.environ.get("PARCELSENTINEL_DEMO")) and hasattr(hal, "play_delivery_scenario")
    store = CredentialStore(":memory:") if demo else CredentialStore()
    journal = None
    try:
        if hasattr(hal, "wait_for_link") and not hal.wait_for_link(timeout=5.0):
            log.warning("no state from ESP32 yet; continuing (latch stays locked on the ESP32)")
        hal.lock()
        log.info("started with %s: %s; credentials in %s", type(hal).__name__, hal.snapshot(),
                 store.path)
        if demo:
            for purpose, pin in (("delivery", DEMO_DELIVERY_PIN), ("retrieval", DEMO_RETRIEVAL_PIN)):
                store.create(purpose, pin=pin, ttl_s=365 * 86400, max_uses=1_000_000, label="demo")
            log.info("demo PINs: delivery %s, retrieval %s", DEMO_DELIVERY_PIN, DEMO_RETRIEVAL_PIN)
            hal.play_delivery_scenario(step_s=1.0, loop=True, delivery_pin=DEMO_DELIVERY_PIN,
                                       retrieval_pin=DEMO_RETRIEVAL_PIN)

        if not demo:
            journal_path = os.environ.get("PARCELSENTINEL_EVENTS_DB") or str(
                Path(store.path).with_name("device-events.db"))
            try:
                journal = EventJournal(journal_path)
                log.info("Local event journal: %s", journal_path)
            except Exception:
                log.error("Event journal unavailable; continuing with local access control")
        controller = Controller(hal, store, journal=journal)
        while not stop.is_set():
            ev = hal.wait_event(timeout=0.5)
            if ev is not None:
                controller.handle(ev)
            controller.tick()  # timed actions (automatic door close)
    except Exception:
        log.exception("controller crashed")
        return 1
    finally:
        hal.close()  # sends LOCK; the ESP32 also locks when the heartbeat stops
        if journal is not None:
            journal.close()
        store.close()
        log.info("stopped; latch locked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
