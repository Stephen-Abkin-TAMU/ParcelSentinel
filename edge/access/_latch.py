"""Latch driver: 12 V fail-secure solenoid behind a MOSFET board on one GPIO pin.

PRIVATE to edge.access. Nothing outside edge/access may import this module (design rule 1).
Unlocking is a timed pulse capped at max_pulse_s. The pin idles low (solenoid off = locked).
Relocking is mechanical when the lid closes, so there is no "lock" command.
"""

from __future__ import annotations

from gpiozero import DigitalOutputDevice


class GpioLatch:
    def __init__(self, pin: int, active_high: bool, max_pulse_s: float, hw_timer: bool) -> None:
        self.max_pulse_s = min(max_pulse_s, 10.0)
        self._dev = DigitalOutputDevice(pin, active_high=active_high, initial_value=False)
        self._hw_timer = hw_timer
        self._until: float | None = None

    @property
    def is_released(self) -> bool:
        return self._until is not None

    def pulse(self, seconds: float, now: float) -> float:
        duration = max(0.0, min(seconds, self.max_pulse_s))
        self._until = now + duration
        if self._hw_timer:
            # gpiozero's own timer thread turns the solenoid off even if our loop stalls.
            self._dev.blink(on_time=duration, off_time=0.1, n=1, background=True)
        else:
            self._dev.on()
        return duration

    def update(self, now: float) -> bool:
        """Turn the solenoid off once the pulse is over. Returns True when it just turned off."""
        if self._until is not None and now >= self._until:
            self._dev.off()
            self._until = None
            return True
        return False

    def close(self) -> None:
        self._dev.off()
        self._dev.close()
