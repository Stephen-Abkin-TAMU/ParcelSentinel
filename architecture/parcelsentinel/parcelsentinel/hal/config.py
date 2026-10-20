"""Hardware constants for the Pi side. Single source of truth: keep this in sync
with the interface doc (hal/protocol.py) and the ESP32 firmware.

The ESP32 owns every physical I/O pin (load cell/HX711, reed switch, keypad,
latch MOSFET, LED, buzzer), so the Pi has no GPIO pin map. The ESP32 pin
assignments live in firmware/esp32/include/pins.h."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HardwareConfig:
    # ESP32 DevKit over USB. CP2102/CH340 boards enumerate as /dev/ttyUSB0;
    # boards with native USB appear as /dev/ttyACM0. Prefer a stable
    # /dev/serial/by-id/... path on the Pi. PARCELSENTINEL_SERIAL overrides.
    serial_device: str = "/dev/ttyUSB0"
    serial_baud: int = 115200

    # Pi -> ESP32 heartbeat. The ESP32 locks (and refuses UNLOCK) if it hears
    # nothing from the Pi for 1.5 s (Config::link_timeout_ms in the firmware,
    # which must stay >= 2x heartbeat_interval_s).
    heartbeat_interval_s: float = 0.5
    # Pi side: no message from the ESP32 for this long -> LINK_LOST.
    link_timeout_s: float = 2.0
    # How long to wait for a command acknowledgement.
    ack_timeout_s: float = 1.0

    # Hard ceiling on any single unlock. The ESP32 firmware enforces its own
    # copy of this limit; the Pi clamps requests and runs a backup relock
    # timer as well. Also protects the solenoid: many 12 V latches are only
    # rated for short duty cycles.
    max_unlock_s: float = 10.0

    camera_device: str = "/dev/video0"
