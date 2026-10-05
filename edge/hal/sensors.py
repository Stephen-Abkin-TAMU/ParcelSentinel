"""Box sensors: IR break-beam (package), reed switch (lid), PIR (motion).

GpioSensors reads raw pin levels through gpiozero and maps them with the configured polarity, so
the same code runs on the Pi and under gpiozero's MockFactory. SimSensorRig drives the mock pins.
SensorPoller debounces readings and turns changes into timestamped state-log entries.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from gpiozero import DigitalInputDevice

from edge.config import GpioConfig
from edge.hal.gpio import level_to_bool
from edge.state.model import Entry


@dataclass(frozen=True)
class SensorReading:
    package_present: bool
    lid_closed: bool
    motion: bool


class Sensors(Protocol):
    def read(self) -> SensorReading: ...
    def close(self) -> None: ...


class GpioSensors:
    def __init__(self, cfg: GpioConfig) -> None:
        self.cfg = cfg
        # Break-beam receiver is open-collector and the reed switch shorts to ground: both need pull-ups.
        self._beam = DigitalInputDevice(cfg.beam, pull_up=True)
        self._reed = DigitalInputDevice(cfg.reed, pull_up=True)
        self._pir = DigitalInputDevice(cfg.pir, pull_up=cfg.pir_active_level == "low")

    def read(self) -> SensorReading:
        return SensorReading(
            package_present=level_to_bool(self._beam.pin.state, self.cfg.beam_broken_level),
            lid_closed=level_to_bool(self._reed.pin.state, self.cfg.reed_closed_level),
            motion=level_to_bool(self._pir.pin.state, self.cfg.pir_active_level),
        )

    def close(self) -> None:
        for d in (self._beam, self._reed, self._pir):
            d.close()


class SimSensorRig:
    """Drives MockFactory pins as if the physical world changed. Sim/test only."""

    def __init__(self, cfg: GpioConfig) -> None:
        from gpiozero import Device

        self.cfg = cfg
        self._factory = Device.pin_factory

    def _drive(self, pin: int, active: bool, active_level: str) -> None:
        p = self._factory.pin(pin)
        high = active == (active_level == "high")
        p.drive_high() if high else p.drive_low()

    def set_package(self, present: bool) -> None:
        self._drive(self.cfg.beam, present, self.cfg.beam_broken_level)

    def set_lid(self, closed: bool) -> None:
        self._drive(self.cfg.reed, closed, self.cfg.reed_closed_level)

    def set_motion(self, active: bool) -> None:
        self._drive(self.cfg.pir, active, self.cfg.pir_active_level)


class SensorPoller:
    """Debounce raw readings; emit an Entry only after a value is stable for `debounce_s`."""

    FIELDS = (
        ("package_present", "package", "present", "absent"),
        ("lid_closed", "lid", "closed", "open"),
        ("motion", "motion", "active", "inactive"),
    )

    def __init__(self, sensors: Sensors, debounce_s: float) -> None:
        self.sensors = sensors
        self.debounce_s = debounce_s
        self.stable = sensors.read()
        self._pending: dict[str, tuple[bool, float]] = {}

    def poll(self, now: float) -> list[Entry]:
        reading = self.sensors.read()
        out: list[Entry] = []
        for attr, kind, true_value, false_value in self.FIELDS:
            raw = getattr(reading, attr)
            if raw == getattr(self.stable, attr):
                self._pending.pop(attr, None)
                continue
            seen = self._pending.get(attr)
            if seen is None or seen[0] != raw:
                self._pending[attr] = (raw, now)
                seen = self._pending[attr]
            if now - seen[1] >= self.debounce_s:
                self.stable = SensorReading(**{**self.stable.__dict__, attr: raw})
                self._pending.pop(attr, None)
                out.append(Entry(now, kind, true_value if raw else false_value))
        return out
