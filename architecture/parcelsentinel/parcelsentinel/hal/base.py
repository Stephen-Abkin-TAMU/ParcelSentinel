"""Hardware abstraction layer interface for ParcelSentinel.

Everything above this layer (state machine, app backend, camera logic) talks to
a HAL instance and consumes Events from its queue. Nothing else talks to the
ESP32, which is what lets the same controller code run on a laptop against
MockHAL.

The ESP32 owns the physical I/O and is the primary enforcer of latch safety
(see hal/protocol.py). This base class adds a second layer on the Pi: unlock
requests are clamped, a backup relock timer sends LOCK, and close() locks.
Events are derived here from ESP32 state reports, so every backend produces
them identically.
"""
from __future__ import annotations

import enum
import logging
import queue
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from .config import HardwareConfig
from .protocol import LOCKED, UNLOCKED, WINCH_IDLE

log = logging.getLogger(__name__)


class HALError(RuntimeError):
    """The ESP32 did not acknowledge a command (link down, timeout, or rejected)."""


class EventType(enum.Enum):
    DOOR_OPENED = "door_opened"
    DOOR_CLOSED = "door_closed"
    PACKAGE_PLACED = "package_placed"
    PACKAGE_REMOVED = "package_removed"
    LATCH_UNLOCKED = "latch_unlocked"
    LATCH_LOCKED = "latch_locked"
    TAMPER_DETECTED = "tamper_detected"
    TAMPER_CLEARED = "tamper_cleared"
    PIN_ENTERED = "pin_entered"        # data: {"pin": "..."}; never log the data
    LINK_LOST = "link_lost"            # ESP32 silent; it locks on its own
    LINK_RESTORED = "link_restored"
    WINCH_STATE = "winch_state"        # data: {"winch": "IDLE"|"CLOSING"|"PAYING_OUT"|"FAULT"}


@dataclass(frozen=True)
class Event:
    type: EventType
    ts: float = field(default_factory=time.time)
    data: dict = field(default_factory=dict)


# (state field, event when it becomes truthy/UNLOCKED, event otherwise)
_EDGES = (
    ("door_open", EventType.DOOR_OPENED, EventType.DOOR_CLOSED),
    ("package_present", EventType.PACKAGE_PLACED, EventType.PACKAGE_REMOVED),
    ("lock_state", EventType.LATCH_UNLOCKED, EventType.LATCH_LOCKED),
    ("tamper", EventType.TAMPER_DETECTED, EventType.TAMPER_CLEARED),
)


class HAL(ABC):
    """Subclasses implement the transport to the ESP32 (_send_command). This base
    class owns the cached device state, event derivation, and the Pi-side latch
    safety policy (clamp, backup relock, lock on close)."""

    def __init__(self, config: Optional[HardwareConfig] = None) -> None:
        self.config = config or HardwareConfig()
        self.events: "queue.Queue[Event]" = queue.Queue()
        self._state_mutex = threading.Lock()
        self._state: Optional[dict] = None   # None until the first ESP32 state report
        self._link_up = False
        self._latch_mutex = threading.RLock()
        self._relock_timer: Optional[threading.Timer] = None
        self._closed = False

    # ---- transport each backend must provide -----------------------------
    @abstractmethod
    def _send_command(self, cmd: str, **args) -> dict:
        """Send a command and return its ack. Raise HALError if none arrives."""

    @abstractmethod
    def _close_backend(self) -> None: ...

    # ---- state reported by the ESP32 ---------------------------------------
    def _get(self, key: str, default):
        with self._state_mutex:
            return default if self._state is None else self._state[key]

    def door_is_open(self) -> bool:
        return bool(self._get("door_open", False))

    def package_present(self) -> bool:
        return bool(self._get("package_present", False))

    def weight_g(self) -> Optional[float]:
        return self._get("weight_g", None)

    def latch_is_unlocked(self) -> bool:
        return self._get("lock_state", LOCKED) == UNLOCKED

    def tamper(self) -> bool:
        return bool(self._get("tamper", False))

    def link_up(self) -> bool:
        return self._link_up

    def winch_state(self) -> str:
        return self._get("winch", WINCH_IDLE)

    def snapshot(self) -> dict:
        return {
            "link_up": self.link_up(),
            "door_open": self.door_is_open(),
            "package_present": self.package_present(),
            "weight_g": self.weight_g(),
            "latch_unlocked": self.latch_is_unlocked(),
            "tamper": self.tamper(),
            "winch": self.winch_state(),
        }

    def _apply_state(self, update: dict) -> None:
        """Merge a (possibly partial) state report and emit an event per changed field.
        The first full report only initializes the cache."""
        with self._state_mutex:
            if self._state is None:
                if not all(k in update for k, _, _ in _EDGES):
                    return  # can't initialize from a partial update (e.g. an ack)
                self._state = {k: update[k] for k in ("door_open", "package_present", "weight_g",
                                                      "lock_state", "tamper")}
                self._state["winch"] = update.get("winch", WINCH_IDLE)  # older firmware omits it
                return
            prev = dict(self._state)
            for k in self._state:
                if k in update:
                    self._state[k] = update[k]
            cur = dict(self._state)
        for key, on_true, on_false in _EDGES:
            if key in update and prev[key] != cur[key]:
                active = cur[key] == UNLOCKED if key == "lock_state" else bool(cur[key])
                data = {"weight_g": cur["weight_g"]} if key == "package_present" else {}
                self._emit(on_true if active else on_false, data)
        if "winch" in update and prev["winch"] != cur["winch"]:
            self._emit(EventType.WINCH_STATE, {"winch": cur["winch"]})

    def _set_link(self, up: bool) -> None:
        if up == self._link_up:
            return
        self._link_up = up
        if up:
            log.info("ESP32 link up")
        else:
            log.warning("ESP32 link lost; ESP32 will hold the latch locked")
        self._emit(EventType.LINK_RESTORED if up else EventType.LINK_LOST)

    # ---- shared behaviour --------------------------------------------------
    def _emit(self, etype: EventType, data: Optional[dict] = None) -> None:
        log.debug("event %s", etype.value)
        self.events.put(Event(etype, data=data or {}))

    def wait_event(self, timeout: Optional[float] = None) -> Optional[Event]:
        try:
            return self.events.get(timeout=timeout)
        except queue.Empty:
            return None

    def _command(self, cmd: str, **args) -> dict:
        ack = self._send_command(cmd, **args)
        if "lock_state" in ack:
            self._apply_state({"lock_state": ack["lock_state"]})
        if ack.get("result") != "OK":
            raise HALError(f"{cmd} {ack.get('result')}: {ack.get('detail', '')}".rstrip(": "))
        return ack

    def unlock(self, duration_s: float, reason: str = "") -> float:
        """Ask the ESP32 to release the fail-secure latch for up to duration_s seconds.
        Returns the duration actually granted (clamped to max_unlock_s), or 0.0 if
        the ESP32 did not confirm; in that case the latch stays locked."""
        if duration_s <= 0:
            raise ValueError("duration_s must be positive")
        granted = min(duration_s, self.config.max_unlock_s)
        if granted < duration_s:
            log.warning("unlock of %.1fs clamped to %.1fs", duration_s, granted)
        with self._latch_mutex:
            if self._closed:
                raise RuntimeError("HAL is closed")
            self._cancel_relock()
            try:
                self._command("UNLOCK", duration_s=granted, reason=reason)
            except HALError as e:
                log.error("unlock not confirmed, latch stays locked: %s", e)
                return 0.0
            # Backup only: the ESP32 relocks on its own timer.
            self._relock_timer = threading.Timer(granted, self._auto_relock)
            self._relock_timer.daemon = True
            self._relock_timer.start()
        return granted

    def lock(self) -> bool:
        """Lock now. Never raises; returns False if the ESP32 did not confirm
        (it still locks on its own timer or on link loss)."""
        with self._latch_mutex:
            self._cancel_relock()
            if self._closed:
                return False
            try:
                self._command("LOCK")
                return True
            except HALError as e:
                log.error("lock not confirmed: %s", e)
                return False

    def beep(self, duration_s: float = 0.1) -> None:
        try:
            self._command("BEEP", duration_s=duration_s)
        except HALError as e:
            log.warning("beep failed: %s", e)

    def set_led(self, on: bool) -> None:
        try:
            self._command("LED", on=on)
        except HALError as e:
            log.warning("led failed: %s", e)

    def ping(self) -> dict:
        return self._command("PING")

    def tare(self) -> None:
        """Zero the load cell (platform must be empty). Raises HALError on failure."""
        self._command("TARE")

    def calibrate(self, known_g: float, step: int) -> None:
        """Calibrate the two-cell platform from a known weight on the tared platform.

        Step 1 with the weight toward cell A, then step 2 toward cell B; the
        ESP32 solves each cell's scale from the pair and saves them.
        """
        if known_g <= 0:
            raise ValueError("known_g must be positive")
        if step not in (1, 2):
            raise ValueError("step must be 1 or 2")
        self._command("CALIBRATE", known_g=known_g, step=step)

    def close_door(self) -> bool:
        """Ask the ESP32 to winch the door shut. Returns True if it accepted; the
        ESP32 then runs the cycle on its own and reports progress in `winch`.
        Never touches the latch."""
        try:
            self._command("CLOSE_DOOR")
            return True
        except HALError as e:
            log.warning("close door not started: %s", e)
            return False

    def release_winch(self, duration_s: float) -> bool:
        """Pay line out (loosen only, never reel in) for duration_s seconds; the
        ESP32 caps it. For freeing a tight line and calibrating slack."""
        if duration_s <= 0:
            raise ValueError("duration_s must be positive")
        try:
            self._command("WINCH_RELEASE", duration_s=duration_s)
            return True
        except HALError as e:
            log.warning("winch release not started: %s", e)
            return False

    def jog_winch(self, direction: str, duration_s: float) -> bool:
        """Bring-up/recovery: drive the winch "IN" or "OUT" for up to 5 s (ESP32
        cap), with no automatic pay-back. A reel-in jog stops on a key press."""
        if direction not in ("IN", "OUT"):
            raise ValueError("direction must be IN or OUT")
        if duration_s <= 0:
            raise ValueError("duration_s must be positive")
        try:
            self._command("WINCH_JOG", direction=direction, duration_s=duration_s)
            return True
        except HALError as e:
            log.warning("winch jog not started: %s", e)
            return False

    def stop_winch(self) -> bool:
        """Abort the winch (it releases the line if reeling) and clear a FAULT."""
        try:
            self._command("WINCH_STOP")
            return True
        except HALError as e:
            log.warning("winch stop not confirmed: %s", e)
            return False

    def _auto_relock(self) -> None:
        log.info("backup relock timer fired")
        self.lock()

    def _cancel_relock(self) -> None:
        if self._relock_timer is not None:
            self._relock_timer.cancel()
            self._relock_timer = None

    def close(self) -> None:
        with self._latch_mutex:
            if self._closed:
                return
            self.lock()
            self._closed = True
        self._close_backend()

    def __enter__(self) -> "HAL":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
