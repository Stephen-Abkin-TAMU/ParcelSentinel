"""Real backend: the ESP32 over USB serial (protocol in hal/protocol.py).

Two daemon threads: a reader that parses ESP32 messages (state, pin_entered,
ack) and a heartbeat that keeps the ESP32's link watchdog fed and declares
LINK_LOST when the ESP32 goes quiet. If the USB device disappears, the reader
keeps trying to reopen it; the ESP32 holds the latch locked meanwhile."""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Optional

from . import protocol
from .base import HAL, EventType, HALError
from .config import HardwareConfig

log = logging.getLogger(__name__)


def serial_device(config: HardwareConfig) -> str:
    return os.environ.get("PARCELSENTINEL_SERIAL") or config.serial_device


class RealHAL(HAL):
    def __init__(self, config: Optional[HardwareConfig] = None, *, port=None) -> None:
        """port: an already-open pyserial-like object (readline/write/close); tests
        pass a fake ESP32 here. By default the configured device is opened."""
        super().__init__(config)
        self._owns_port = port is None
        self._port = port if port is not None else self._open()
        self._write_mutex = threading.Lock()
        self._pending: dict = {}           # request_id -> [threading.Event, ack or None]
        self._pending_mutex = threading.Lock()
        self._last_rx = 0.0
        self._stop = threading.Event()
        self._threads = [
            threading.Thread(target=self._reader, daemon=True, name="esp32-reader"),
            threading.Thread(target=self._heartbeat, daemon=True, name="esp32-heartbeat"),
        ]
        for t in self._threads:
            t.start()
        log.info("RealHAL ready on %s", serial_device(self.config) if self._owns_port else "injected port")

    def _open(self):
        import serial  # lazy: mock users don't need pyserial
        port = serial.Serial()
        port.port = serial_device(self.config)
        port.baudrate = self.config.serial_baud
        port.timeout = 0.1
        # DevKit boards wire DTR/RTS to EN/IO0; keep them released so opening
        # the port doesn't reset the ESP32 (a reset is safe, just slow).
        port.dtr = False
        port.rts = False
        port.open()
        return port

    def wait_for_link(self, timeout: float = 3.0) -> bool:
        """Block until the first ESP32 state report arrives."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.link_up() and self._state is not None:
                return True
            time.sleep(0.02)
        return False

    # ---- transport ---------------------------------------------------------
    def _write(self, msg: dict) -> None:
        data = protocol.encode(msg)
        with self._write_mutex:
            if self._port is None:
                raise OSError("serial port not open")
            self._port.write(data)
            flush = getattr(self._port, "flush", None)
            if flush:
                flush()

    def _send_command(self, cmd: str, **args) -> dict:
        msg = protocol.command(cmd, **args)
        rid = msg["request_id"]
        slot = [threading.Event(), None]
        with self._pending_mutex:
            self._pending[rid] = slot
        try:
            try:
                self._write(msg)
            except Exception as e:
                raise HALError(f"{cmd}: write failed ({e})") from None
            if not slot[0].wait(self.config.ack_timeout_s):
                raise HALError(f"{cmd}: no ack within {self.config.ack_timeout_s:.1f}s")
            return slot[1]
        finally:
            with self._pending_mutex:
                self._pending.pop(rid, None)

    def _handle(self, msg: dict) -> None:
        mtype = msg["type"]
        if mtype == "state":
            self._apply_state(msg)
        elif mtype == "ack":
            with self._pending_mutex:
                slot = self._pending.get(msg.get("request_id"))
            if slot is None:
                log.warning("ack for unknown request %r", msg.get("request_id"))
                return
            slot[1] = msg
            slot[0].set()
        elif mtype == "pin_entered":
            pin = msg.get("pin")
            if isinstance(pin, str) and pin:
                self._emit(EventType.PIN_ENTERED, {"pin": pin})
        elif mtype == "log":
            log.info("esp32: %s", msg.get("msg"))
        else:
            log.debug("ignoring message type %r", mtype)

    def _reader(self) -> None:
        while not self._stop.is_set():
            port = self._port
            if port is None:
                self._reopen()
                continue
            try:
                line = port.readline()
            except Exception as e:
                if self._stop.is_set():
                    return
                log.error("serial read failed: %s", e)
                self._drop_port()
                continue
            if not line:
                continue
            try:
                msg = protocol.decode(line.strip())
            except protocol.ProtocolError as e:
                log.warning("ignoring malformed line: %s", e)
                continue
            self._last_rx = time.monotonic()
            self._set_link(True)
            self._handle(msg)

    def _heartbeat(self) -> None:
        # Send the first heartbeat right away: the firmware rejects UNLOCK until
        # it has heard something else from the Pi.
        while not self._stop.is_set():
            try:
                self._write(protocol.HEARTBEAT)
            except Exception as e:
                log.debug("heartbeat not sent: %s", e)
            if self._link_up and time.monotonic() - self._last_rx > self.config.link_timeout_s:
                self._set_link(False)
            self._stop.wait(self.config.heartbeat_interval_s)

    def _drop_port(self) -> None:
        with self._write_mutex:
            port, self._port = self._port, None
        self._set_link(False)
        if port is not None:
            try:
                port.close()
            except Exception:
                pass

    def _reopen(self) -> None:
        if not self._owns_port:
            self._stop.wait(0.5)
            return
        try:
            port = self._open()
        except Exception as e:
            log.debug("reopen failed: %s", e)
            self._stop.wait(1.0)
            return
        with self._write_mutex:
            self._port = port
        log.info("serial port reopened")

    def _close_backend(self) -> None:
        self._stop.set()
        with self._write_mutex:
            port, self._port = self._port, None
        if port is not None:
            try:
                port.close()
            except Exception:
                log.exception("error closing serial port")
        for t in self._threads:
            if t is not threading.current_thread():
                t.join(timeout=1.0)
