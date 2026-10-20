"""ParcelSentinel HAL. Use create_hal() rather than importing a backend."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from .base import HAL, Event, EventType, HALError
from .config import HardwareConfig

__all__ = ["HAL", "Event", "EventType", "HALError", "HardwareConfig",
           "create_hal", "board_model", "is_raspberry_pi"]


def board_model() -> Optional[str]:
    try:
        return Path("/proc/device-tree/model").read_text(errors="ignore").strip("\x00\n ")
    except OSError:
        return None


def is_raspberry_pi() -> bool:
    return "Raspberry Pi" in (board_model() or "")


def create_hal(backend: Optional[str] = None, config: Optional[HardwareConfig] = None) -> HAL:
    """backend: "real" (ESP32 over USB serial), "mock" or "auto" (default; env
    PARCELSENTINEL_HAL overrides). auto picks real on a Raspberry Pi."""
    backend = (backend or os.environ.get("PARCELSENTINEL_HAL", "auto")).lower()
    if backend == "auto":
        backend = "real" if is_raspberry_pi() else "mock"
    if backend == "real":
        from .real import RealHAL  # lazy: pyserial not needed for mock
        return RealHAL(config)
    if backend == "mock":
        from .mock import MockHAL
        return MockHAL(config)
    raise ValueError(f"unknown HAL backend {backend!r}")
