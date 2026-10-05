"""gpiozero pin factory selection. Sim/tests use MockFactory; the Pi uses gpiozero's default (lgpio)."""

from __future__ import annotations

from gpiozero import Device


def setup_pin_factory(sim: bool):
    if sim:
        from gpiozero.pins.mock import MockFactory

        if not isinstance(Device.pin_factory, MockFactory):
            Device.pin_factory = MockFactory()
    return Device.pin_factory


def level_to_bool(raw_state: int | bool, active_level: str) -> bool:
    """True when the raw pin level equals the configured active level ('low' or 'high')."""
    return bool(raw_state) == (active_level == "high")
