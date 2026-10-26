"""Pi <-> ESP32 serial protocol (newline-delimited JSON over USB serial, 115200 baud).

One JSON object per line, UTF-8, terminated by "\\n". Every message has a "type".
Unknown types and malformed lines are logged and ignored by both sides.

ESP32 -> Pi
  state       Sent on every change and at least every 250 ms.
              {"type":"state","ts":<ms since ESP32 boot>,"package_present":true,
               "weight_g":1234,"door_open":false,"lock_state":"LOCKED","tamper":false,
               "load_cell_ok":true}
              lock_state is "LOCKED" or "UNLOCKED". package_present is decided on
              the ESP32 (calibrated load cell, 200 g on / 100 g off hysteresis,
              500 ms settle). tamper is set when the door opens while the latch
              is locked and cleared when it closes. load_cell_ok is false while
              the HX711 is silent or uncalibrated (package_present then holds).
  pin_entered A complete PIN typed on the keypad (terminated with '#').
              {"type":"pin_entered","ts":<ms>,"pin":"1234"}
              The ESP32 never validates PINs; the Pi owns credentials.
  ack         Reply to every command.
              {"type":"ack","request_id":"...","result":"OK"|"REJECTED"|"ERROR",
               "lock_state":"LOCKED","detail":"..."}
  log         Diagnostics, e.g. "boot", "link lost; latch locked".
              {"type":"log","msg":"..."}

Pi -> ESP32
  command     {"type":"command","cmd":<CMD>,"request_id":"...", ...args}
              UNLOCK  args: duration_s (float), reason (str)
                      ESP32 clamps duration_s to its own max and re-locks on expiry.
              LOCK
              BEEP    args: duration_s
              LED     args: on (bool)
              PING
              TARE       zero both load cells (empty platform); saved in ESP32 flash
              CALIBRATE  args: known_g (float), step (1|2). The platform rests on
                         two cells (A: HX711 DT/SCK on GPIO18/19, B: on GPIO13/12), each
                         with its own scale. Step 1: known weight toward cell A;
                         step 2: toward cell B. Step 2 solves and saves both
                         scales; weight_g is the sum of the two cells.
  heartbeat   {"type":"heartbeat"} every HardwareConfig.heartbeat_interval_s.

Firmware safety rules (the ESP32 enforces these whatever the Pi sends; see
firmware/esp32/lib/sentinel/src/sentinel_core.h):
  * Boot, reset and brown-out leave the latch de-energized (locked).
  * Every unlock auto-relocks after min(duration_s, firmware max) seconds.
  * No message from the Pi for 1.5 s (firmware link timeout) -> lock
    immediately and answer UNLOCK with REJECTED until the Pi sends a
    heartbeat or another non-UNLOCK message.
  * Malformed or unknown commands never change the latch.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Optional

LOCKED = "LOCKED"
UNLOCKED = "UNLOCKED"

STATE_FIELDS = ("package_present", "weight_g", "door_open", "lock_state", "tamper")


class ProtocolError(ValueError):
    pass


def encode(msg: dict) -> bytes:
    return (json.dumps(msg, separators=(",", ":")) + "\n").encode("utf-8")


def decode(line: bytes) -> dict:
    """Parse one line. Raises ProtocolError for anything that isn't a typed JSON object."""
    try:
        msg = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ProtocolError(f"bad line {line[:80]!r}: {e}") from None
    if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
        raise ProtocolError(f"not a typed message: {line[:80]!r}")
    if msg["type"] == "state":
        missing = [f for f in STATE_FIELDS if f not in msg]
        if missing:
            raise ProtocolError(f"state message missing {missing}")
        if msg["lock_state"] not in (LOCKED, UNLOCKED):
            raise ProtocolError(f"bad lock_state {msg['lock_state']!r}")
    return msg


def command(cmd: str, request_id: Optional[str] = None, **args: Any) -> dict:
    return {"type": "command", "cmd": cmd, "request_id": request_id or uuid.uuid4().hex[:12], **args}


HEARTBEAT = {"type": "heartbeat"}
