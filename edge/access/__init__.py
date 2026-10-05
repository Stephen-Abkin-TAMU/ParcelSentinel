"""Access control package. Public surface: AccessController, PinStore, keypads, and the factory below.

The latch driver (edge.access._latch) is private: only this package constructs it, so nothing
else in the codebase has a code path to the latch.
"""

from __future__ import annotations

from collections.abc import Callable

from edge.access._latch import GpioLatch
from edge.access.controller import AccessController
from edge.access.keypad import Keypad, MatrixKeypad, SimKeypad
from edge.access.pin import PinStore
from edge.config import EdgeConfig
from edge.state.model import Entry

__all__ = ["AccessController", "Keypad", "MatrixKeypad", "PinStore", "SimKeypad", "build_access_controller"]


def build_access_controller(
    cfg: EdgeConfig,
    pins: PinStore,
    package_present: Callable[[], bool],
    emit: Callable[[Entry], None],
) -> AccessController:
    latch = GpioLatch(
        cfg.gpio.latch,
        active_high=cfg.gpio.latch_active_high,
        max_pulse_s=cfg.latch.max_pulse_s,
        hw_timer=not cfg.sim,
    )
    return AccessController(cfg.keypad, cfg.latch, latch, pins, package_present, emit)


def build_keypad(cfg: EdgeConfig) -> Keypad:
    if cfg.sim:
        return SimKeypad()
    return MatrixKeypad(cfg.gpio.keypad_rows, cfg.gpio.keypad_cols, cfg.keypad.layout, cfg.keypad.scan_settle_s)
