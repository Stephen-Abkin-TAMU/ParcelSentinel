"""Event handling for the controller daemon.

Today this covers PIN authentication, alarms and the automatic door close.
The temporal state machine (delivery / retrieval / suspicious classification)
will plug in here as well; it consumes the same events. Only this
deterministic code ever asks the HAL to unlock or to close the door.

Auto-close: every time the door opens, the door is winched shut auto_close_s
(10 s) later if it is still open. A package placed or removed while the door is
open restarts the countdown. The trigger does not depend on the box being empty
or on the weight, so each delivery runs the same cycle no matter how many
packages are already inside.
Closing the door by hand cancels it. If the latch is still energized when the
delay ends, the close waits for the relock (the ESP32 refuses to reel in while
the latch is energized). The ESP32 owns the motion and its safety limits.
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Optional

from auth import CredentialStore
from hal import HAL, Event, EventType
from hal.protocol import WINCH_FAULT

log = logging.getLogger("parcelsentinel")

ACCEPT_BEEP_S = 0.1
REJECT_BEEP_S = 0.6
LOCKOUT_BEEP_S = 1.5
ALARM_BEEP_S = 2.0
AUTO_CLOSE_S = 10.0


class Controller:
    def __init__(self, hal: HAL, store: CredentialStore, *, unlock_s: float = 8.0, journal=None,
                 auto_close_s: Optional[float] = AUTO_CLOSE_S,
                 clock: Callable[[], float] = time.monotonic) -> None:
        """auto_close_s=None disables the automatic door close."""
        self.hal = hal
        self.store = store
        self.unlock_s = unlock_s
        self.journal = journal
        self.auto_close_s = auto_close_s
        self._clock = clock
        self._close_due: Optional[float] = None
        self._close_reason = ""

    def _record(self, kind, data=None, **kwargs):
        if self.journal is not None:
            try:
                self.journal.record(kind, data, **kwargs)
            except Exception:
                # Recording must never take down local access control.
                log.error("Event recording failed; local access control continues")

    def handle(self, ev: Event) -> None:
        if ev.type is EventType.PIN_ENTERED:
            self._on_pin(ev.data.get("pin", ""))  # never log the PIN
            return
        log.info("event %s %s", ev.type.value, ev.data or "")
        self._record(ev.type.value, ev.data, timestamp=ev.ts)
        if ev.type is EventType.TAMPER_DETECTED:
            log.warning("door opened while locked: possible forced entry")
            self.hal.beep(ALARM_BEEP_S)
        elif ev.type is EventType.LINK_LOST:
            log.warning("ESP32 link lost: no sensor data; ESP32 holds the latch locked")
        elif ev.type is EventType.DOOR_OPENED:
            self._arm_auto_close("opened")
        elif ev.type is EventType.PACKAGE_PLACED:
            self._arm_auto_close("placed")
        elif ev.type is EventType.PACKAGE_REMOVED:
            self._arm_auto_close("removed")
        elif ev.type is EventType.DOOR_CLOSED:
            if self._close_due is not None:
                log.info("door closed; automatic close cancelled")
            self._close_due = None
        elif ev.type is EventType.WINCH_STATE and ev.data.get("winch") == WINCH_FAULT:
            log.error("door winch fault: the door did not close in time; check for an "
                      "obstruction (the ESP32 released the line; the door is still open)")

    def tick(self) -> None:
        """Call regularly from the main loop (every <= 0.5 s)."""
        due = self._close_due
        if due is None or self._clock() < due:
            return
        if not self.hal.door_is_open():
            self._close_due = None
            return
        if self.hal.latch_is_unlocked():
            return  # the ESP32 relocks within max_unlock_s; close after that
        self._close_due = None
        if self.hal.close_door():
            log.info("closing the door automatically (%.0fs after the %s)",
                     self.auto_close_s, self._close_reason)
        else:
            log.error("automatic door close was not started; the door is still open")

    def _arm_auto_close(self, reason: str) -> None:
        if self.auto_close_s is None or not self.hal.door_is_open():
            return
        self._close_due = self._clock() + self.auto_close_s  # a later change restarts it
        self._close_reason = "door opened" if reason == "opened" else f"package was {reason}"
        log.info("%s; closing the door in %.0fs", self._close_reason, self.auto_close_s)

    def _on_pin(self, pin: str) -> None:
        t0 = time.monotonic()
        decision = self.store.verify(pin)
        cred = decision.credential
        who = f"credential #{cred.id} ({cred.purpose})" if cred else "no matching credential"
        if not decision.accepted:
            self._record("access_denied", {"reason": decision.reason})
            if decision.locked_until:
                log.warning("PIN rejected (%s, %s); keypad locked out until %s", decision.reason,
                            who, time.strftime("%H:%M:%S", time.localtime(decision.locked_until)))
                self.hal.beep(LOCKOUT_BEEP_S)
            else:
                log.warning("PIN rejected (%s, %s)", decision.reason, who)
                self.hal.beep(REJECT_BEEP_S)
            return
        self._record("access_granted", {"purpose": cred.purpose})
        granted = self.hal.unlock(self.unlock_s, reason=f"{cred.purpose.upper()}_PIN")
        self._record("unlock_result", {"confirmed": bool(granted), "duration_s": granted})
        ms = (time.monotonic() - t0) * 1000
        if granted:
            log.info("PIN accepted (%s, use %d/%d); unlocked for %.1fs, %.0f ms after entry",
                     who, cred.uses, cred.max_uses, granted, ms)
            self.hal.beep(ACCEPT_BEEP_S)
        else:
            log.error("PIN accepted (%s) but the ESP32 did not confirm the unlock", who)
            self.hal.beep(REJECT_BEEP_S)
