"""Access control: the ONLY code path that can release the latch.

Inputs are keypad keys. The delivery key releases the latch only when the package sensor reads
empty. A resident PIN (4-6 digits + confirm) is checked against the stored argon2 hash. Too many
consecutive failures lock the keypad out. Every attempt is logged to the state log without digits.
Network, cloud, vision and dashboard have no reference to this object's latch.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from edge.access.pin import PinStore
from edge.config import KeypadConfig, LatchConfig
from edge.state.model import Entry

log = logging.getLogger(__name__)


class AccessController:
    def __init__(
        self,
        keypad_cfg: KeypadConfig,
        latch_cfg: LatchConfig,
        latch,  # edge.access._latch.GpioLatch, injected by edge.access.build_access_controller
        pins: PinStore,
        package_present: Callable[[], bool],
        emit: Callable[[Entry], None],
    ) -> None:
        self._kcfg = keypad_cfg
        self._lcfg = latch_cfg
        self._latch = latch
        self._pins = pins
        self._package_present = package_present
        self._emit = emit
        self._buffer = ""
        self._last_key_t = 0.0
        self._failures = 0
        self._lockout_until: float | None = None

    @property
    def latch_released(self) -> bool:
        return self._latch.is_released

    @property
    def locked_out(self) -> bool:
        return self._lockout_until is not None

    def handle_key(self, key: str, now: float) -> None:
        self._expire(now)
        self._last_key_t = now
        k = self._kcfg

        if key == k.delivery_key:
            self._buffer = ""
            if self._lockout_until is not None:
                return
            if self._package_present():
                self._emit(Entry(now, "delivery_key", "rejected"))
            else:
                self._emit(Entry(now, "delivery_key", "accepted"))
                self._release(now)
            return

        if key == k.confirm_key:
            attempt, self._buffer = self._buffer, ""
            if self._lockout_until is not None:
                self._emit(Entry(now, "pin", "rejected_locked_out"))
                return
            if not attempt:
                return
            if self._pins.verify(attempt):
                self._failures = 0
                self._emit(Entry(now, "pin", "valid"))
                self._release(now)
            else:
                self._failures += 1
                self._emit(Entry(now, "pin", "invalid"))
                if self._failures >= k.max_failures:
                    self._lockout_until = now + k.lockout_s
                    self._emit(Entry(now, "lockout", "started"))
                    log.info("keypad locked out for %.0fs after %d failures", k.lockout_s, self._failures)
            return

        if key.isdigit() and self._lockout_until is None and len(self._buffer) <= k.pin_max_len:
            self._buffer += key  # one extra digit allowed so an over-long entry fails verification

    def update(self, now: float) -> None:
        """Call every loop iteration: ends latch pulses, lockouts and stale partial entries."""
        if self._latch.update(now):
            self._emit(Entry(now, "latch", "engaged"))
        self._expire(now)

    def _expire(self, now: float) -> None:
        if self._lockout_until is not None and now >= self._lockout_until:
            self._lockout_until = None
            self._failures = 0
            self._emit(Entry(now, "lockout", "ended"))
        if self._buffer and now - self._last_key_t > self._kcfg.entry_timeout_s:
            self._buffer = ""

    def _release(self, now: float) -> None:
        self._latch.pulse(self._lcfg.pulse_s, now)
        self._emit(Entry(now, "latch", "released"))

    def close(self) -> None:
        self._latch.close()
