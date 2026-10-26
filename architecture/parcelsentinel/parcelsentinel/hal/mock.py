"""In-memory backend for laptops, CI and demos. No hardware or pyserial needed.

MockHAL emulates the ESP32 firmware in-process: it keeps the device state,
answers commands with acks, enforces the firmware's own unlock clamp and
auto-relock, and feeds state reports through the same HAL._apply_state path
the serial backend uses."""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from .base import HAL, EventType, HALError
from .config import HardwareConfig
from .protocol import LOCKED, UNLOCKED

log = logging.getLogger(__name__)


class MockHAL(HAL):
    def __init__(self, config: Optional[HardwareConfig] = None, *, door_open: bool = False) -> None:
        super().__init__(config)
        self._sim = threading.RLock()
        self._dev = {"door_open": door_open, "package_present": False, "weight_g": 0,
                     "lock_state": LOCKED, "tamper": False}
        self._dev_link = True
        self._fw_timer: Optional[threading.Timer] = None
        self.led = False
        self.beep_count = 0  # handy for tests
        self._link_up = True  # connected from the start; no LINK_RESTORED event
        self._report()

    def _report(self, **changes) -> None:
        with self._sim:
            self._dev.update(changes)
            if not self._dev_link:
                return  # the Pi hears nothing while the link is down
            state = dict(self._dev)
        self._apply_state(state)

    # ---- simulation hooks (the mock's equivalent of physical inputs) ------
    def simulate_door(self, open_: bool) -> None:
        with self._sim:
            changed = open_ != self._dev["door_open"]
            # Same rule as the firmware: opening while locked is tamper;
            # closing the door clears it.
            tamper = (self._dev["lock_state"] == LOCKED) if open_ else False
            tamper = tamper if changed else self._dev["tamper"]
        self._report(door_open=open_, tamper=tamper)

    def simulate_package(self, present: bool, weight_g: float = 1500) -> None:
        self._report(package_present=present, weight_g=weight_g if present else 0)

    def simulate_tamper(self, active: bool) -> None:
        self._report(tamper=active)

    def simulate_pin(self, pin: str) -> None:
        if self._dev_link:
            self._emit(EventType.PIN_ENTERED, {"pin": pin})

    def simulate_link(self, up: bool) -> None:
        """Cut or restore the USB serial link. Like the firmware, losing the link locks."""
        with self._sim:
            self._dev_link = up
            if not up:
                self._fw_relock()
        self._set_link(up)
        if up:
            self._report()

    def play_delivery_scenario(self, step_s: float = 1.0, loop: bool = False, *,
                               delivery_pin: Optional[str] = None,
                               retrieval_pin: Optional[str] = None) -> threading.Thread:
        """Background thread: courier gets the box open, places a package, closes the
        door; then optionally the resident retrieves it.

        With delivery_pin/retrieval_pin the PINs are typed on the emulated keypad,
        so something (the controller) must answer PIN_ENTERED with an unlock.
        Without delivery_pin the scenario unlocks the latch itself."""
        steps = [(self.simulate_pin, (delivery_pin,)) if delivery_pin
                 else (lambda: self.unlock(5, reason="DEMO"), ()),
                 (self.simulate_door, (True,)),
                 (self.simulate_package, (True, 1500)),
                 (self.simulate_door, (False,))]
        if retrieval_pin:
            steps += [(self.simulate_pin, (retrieval_pin,)),
                      (self.simulate_door, (True,)),
                      (self.simulate_package, (False,)),
                      (self.simulate_door, (False,))]
        elif loop:
            steps += [(self.simulate_package, (False,))]  # reset without a retrieval

        def run() -> None:
            while True:
                for fn, args in steps:
                    time.sleep(step_s)
                    if self._closed:
                        return
                    fn(*args)
                if not loop:
                    return

        t = threading.Thread(target=run, daemon=True, name="mock-scenario")
        t.start()
        return t

    # ---- emulated ESP32 firmware -------------------------------------------
    def _fw_relock(self) -> None:
        with self._sim:
            if self._fw_timer is not None:
                self._fw_timer.cancel()
                self._fw_timer = None
            self._dev["lock_state"] = LOCKED
        self._report()

    def _send_command(self, cmd: str, **args) -> dict:
        with self._sim:
            if not self._dev_link:
                raise HALError(f"{cmd}: no ack (link down)")
            if cmd == "UNLOCK":
                granted = min(float(args["duration_s"]), self.config.max_unlock_s)
                if self._fw_timer is not None:
                    self._fw_timer.cancel()
                self._dev["lock_state"] = UNLOCKED
                self._fw_timer = threading.Timer(granted, self._fw_relock)
                self._fw_timer.daemon = True
                self._fw_timer.start()
                log.info("[mock esp32] latch ENERGIZED (unlocked) for %.1fs", granted)
            elif cmd == "LOCK":
                if self._fw_timer is not None:
                    self._fw_timer.cancel()
                    self._fw_timer = None
                self._dev["lock_state"] = LOCKED
                log.info("[mock esp32] latch de-energized (locked)")
            elif cmd == "BEEP":
                self.beep_count += 1
                log.info("[mock esp32] beep %.2fs", args.get("duration_s", 0.1))
            elif cmd == "LED":
                self.led = bool(args.get("on"))
            elif cmd == "CALIBRATE" and not args.get("known_g", 0) > 0:
                return {"type": "ack", "result": "ERROR", "detail": "known_g must be a positive number",
                        "lock_state": self._dev["lock_state"]}
            elif cmd == "CALIBRATE" and args.get("step") not in (1, 2):
                return {"type": "ack", "result": "ERROR", "detail": "step must be 1 or 2",
                        "lock_state": self._dev["lock_state"]}
            elif cmd not in ("PING", "TARE", "CALIBRATE"):
                return {"type": "ack", "result": "ERROR", "detail": f"unknown cmd {cmd}",
                        "lock_state": self._dev["lock_state"]}
            lock_state = self._dev["lock_state"]
        self._report()
        return {"type": "ack", "result": "OK", "lock_state": lock_state}

    def _close_backend(self) -> None:
        with self._sim:
            if self._fw_timer is not None:
                self._fw_timer.cancel()
                self._fw_timer = None
