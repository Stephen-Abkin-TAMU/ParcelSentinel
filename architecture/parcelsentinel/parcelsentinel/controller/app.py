"""Event handling for the controller daemon.

Today this covers PIN authentication and alarms. The temporal state machine
(delivery / retrieval / suspicious classification) will plug in here as well;
it consumes the same events. Only this deterministic code ever asks the HAL to
unlock.
"""
from __future__ import annotations

import logging
import time

from auth import CredentialStore
from hal import HAL, Event, EventType

log = logging.getLogger("parcelsentinel")

ACCEPT_BEEP_S = 0.1
REJECT_BEEP_S = 0.6
LOCKOUT_BEEP_S = 1.5
ALARM_BEEP_S = 2.0


class Controller:
    def __init__(self, hal: HAL, store: CredentialStore, *, unlock_s: float = 8.0) -> None:
        self.hal = hal
        self.store = store
        self.unlock_s = unlock_s

    def handle(self, ev: Event) -> None:
        if ev.type is EventType.PIN_ENTERED:
            self._on_pin(ev.data.get("pin", ""))  # never log the PIN
            return
        log.info("event %s %s", ev.type.value, ev.data or "")
        if ev.type is EventType.TAMPER_DETECTED:
            log.warning("door opened while locked: possible forced entry")
            self.hal.beep(ALARM_BEEP_S)
        elif ev.type is EventType.LINK_LOST:
            log.warning("ESP32 link lost: no sensor data; ESP32 holds the latch locked")

    def _on_pin(self, pin: str) -> None:
        t0 = time.monotonic()
        decision = self.store.verify(pin, package_present=self.hal.package_present())
        cred = decision.credential
        who = f"credential #{cred.id} ({cred.purpose})" if cred else "no matching credential"
        if not decision.accepted:
            if decision.locked_until:
                log.warning("PIN rejected (%s, %s); keypad locked out until %s", decision.reason,
                            who, time.strftime("%H:%M:%S", time.localtime(decision.locked_until)))
                self.hal.beep(LOCKOUT_BEEP_S)
            else:
                log.warning("PIN rejected (%s, %s)", decision.reason, who)
                self.hal.beep(REJECT_BEEP_S)
            return
        granted = self.hal.unlock(self.unlock_s, reason=f"{cred.purpose.upper()}_PIN")
        ms = (time.monotonic() - t0) * 1000
        if granted:
            log.info("PIN accepted (%s, use %d/%d); unlocked for %.1fs, %.0f ms after entry",
                     who, cred.uses, cred.max_uses, granted, ms)
            self.hal.beep(ACCEPT_BEEP_S)
        else:
            log.error("PIN accepted (%s) but the ESP32 did not confirm the unlock", who)
            self.hal.beep(REJECT_BEEP_S)
