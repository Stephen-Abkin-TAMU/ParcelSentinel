"""RealHAL against a fake ESP32 serial port. Exercises the real protocol code
(framing, acks, heartbeat, link loss) without hardware or pyserial."""
import json
import queue
import threading
import time

import pytest

from hal import EventType, HardwareConfig
from hal import protocol
from hal.real import RealHAL

FAST = HardwareConfig(heartbeat_interval_s=0.05, link_timeout_s=0.3, ack_timeout_s=0.3,
                      max_unlock_s=10.0)


class FakeEsp32Port:
    """Pretends to be the ESP32 firmware on the other end of the USB cable."""

    def __init__(self):
        self.rx = queue.Queue()      # bytes the Pi will read
        self.commands = []           # commands the Pi sent
        self.heartbeats = 0
        self.silent = False          # stop answering (cable pulled / firmware hung)
        self.state = {"type": "state", "ts": 0, "package_present": False, "weight_g": 0,
                      "door_open": False, "lock_state": "LOCKED", "tamper": False}
        self._lock = threading.Lock()
        self.send(self.state)

    # ---- firmware side
    def send(self, msg):
        if not self.silent:
            self.rx.put(protocol.encode(msg) if isinstance(msg, dict) else msg)

    def set_state(self, **changes):
        with self._lock:
            self.state.update(changes)
            self.send(dict(self.state))

    # ---- pyserial-like side used by RealHAL
    def readline(self):
        try:
            return self.rx.get(timeout=0.05)
        except queue.Empty:
            return b""

    def write(self, data):
        for line in data.splitlines():
            msg = json.loads(line)
            if msg["type"] == "heartbeat":
                self.heartbeats += 1
                continue
            self.commands.append(msg)
            if self.silent:
                continue
            if msg["cmd"] == "UNLOCK":
                self.state["lock_state"] = "UNLOCKED"
            elif msg["cmd"] == "LOCK":
                self.state["lock_state"] = "LOCKED"
            self.send({"type": "ack", "request_id": msg["request_id"], "result": "OK",
                       "lock_state": self.state["lock_state"]})
            self.send(dict(self.state))

    def close(self):
        pass


def wait_for(pred, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return False


def drain(hal):
    out = []
    while (ev := hal.wait_event(timeout=0.1)) is not None:
        out.append(ev)
    return out


@pytest.fixture
def rig():
    port = FakeEsp32Port()
    hal = RealHAL(FAST, port=port)
    assert hal.wait_for_link(1.0)
    assert [e.type for e in drain(hal)] == [EventType.LINK_RESTORED]
    yield port, hal
    hal.close()


def test_state_reports_become_events(rig):
    port, hal = rig
    port.set_state(door_open=True)
    port.set_state(package_present=True, weight_g=1800)
    port.set_state(door_open=False)
    evs = drain(hal)
    assert [e.type for e in evs] == [EventType.DOOR_OPENED, EventType.PACKAGE_PLACED,
                                     EventType.DOOR_CLOSED]
    assert evs[1].data == {"weight_g": 1800}
    assert hal.package_present() and hal.weight_g() == 1800


def test_unlock_round_trip_and_clamp(rig):
    port, hal = rig
    assert hal.unlock(60, reason="AUTHORIZED_RETRIEVAL") == 10.0
    cmd = port.commands[-1]
    assert cmd["cmd"] == "UNLOCK" and cmd["duration_s"] == 10.0
    assert cmd["reason"] == "AUTHORIZED_RETRIEVAL"
    assert hal.latch_is_unlocked()
    assert hal.lock()
    assert [e.type for e in drain(hal)] == [EventType.LATCH_UNLOCKED, EventType.LATCH_LOCKED]


def test_unlock_without_ack_stays_locked(rig):
    port, hal = rig
    port.silent = True
    assert hal.unlock(2) == 0.0
    assert not hal.latch_is_unlocked()


def test_heartbeat_and_link_loss(rig):
    port, hal = rig
    assert wait_for(lambda: port.heartbeats >= 2)
    port.silent = True
    assert wait_for(lambda: not hal.link_up(), timeout=2.0)
    port.silent = False
    port.set_state()
    assert wait_for(hal.link_up)
    assert [e.type for e in drain(hal)] == [EventType.LINK_LOST, EventType.LINK_RESTORED]


def test_malformed_lines_are_ignored(rig):
    port, hal = rig
    port.send(b"garbage\n")
    port.send(b'{"type":"state","door_open":true}\n')   # missing fields
    port.send(b'{"no_type":1}\n')
    port.set_state(tamper=True)
    assert [e.type for e in drain(hal)] == [EventType.TAMPER_DETECTED]


def test_pin_entered(rig):
    port, hal = rig
    port.send({"type": "pin_entered", "ts": 5, "pin": "1234"})
    evs = drain(hal)
    assert [e.type for e in evs] == [EventType.PIN_ENTERED]
    assert evs[0].data == {"pin": "1234"}


def test_close_sends_lock():
    port = FakeEsp32Port()
    hal = RealHAL(FAST, port=port)
    hal.wait_for_link(1.0)
    hal.close()
    assert port.commands[-1]["cmd"] == "LOCK"
