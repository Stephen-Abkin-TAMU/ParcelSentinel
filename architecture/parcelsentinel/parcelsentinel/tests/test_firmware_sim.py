"""End-to-end: Pi-side RealHAL + Controller against the actual ESP32 firmware
logic (firmware/esp32/lib/sentinel), compiled for the host as fw_sim.
Skipped when no C++ compiler is available."""
import json
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from auth import CredentialStore
from controller.app import Controller
from hal import EventType, HardwareConfig
from hal.real import RealHAL

FW = Path(__file__).resolve().parents[1] / "firmware" / "esp32"
CFG = HardwareConfig(heartbeat_interval_s=0.2, link_timeout_s=1.0, ack_timeout_s=0.5)


@pytest.fixture(scope="session")
def fw_sim(tmp_path_factory):
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        pytest.skip("no C++ compiler for the firmware simulator")
    exe = tmp_path_factory.mktemp("fw") / "fw_sim"
    srcs = [str(FW / "test" / "host" / "fw_sim.cpp")] + \
        [str(p) for p in sorted((FW / "lib" / "sentinel" / "src").glob("*.cpp"))]
    subprocess.run([cxx, "-std=c++17", "-O1", "-pthread", f"-I{FW / 'lib' / 'sentinel' / 'src'}",
                    *srcs, "-o", str(exe)], check=True)
    return str(exe)


class SimPort:
    """pyserial-like wrapper around a running fw_sim process."""

    def __init__(self, exe):
        self.proc = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.lines = queue.Queue()
        self.outputs = {"latch": False, "buzzer": False}
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for raw in iter(self.proc.stdout.readline, b""):
            if b'"sim_out"' in raw:
                self.outputs.update({k: v for k, v in json.loads(raw).items() if k != "type"})
            else:
                self.lines.put(raw)

    def readline(self):
        try:
            return self.lines.get(timeout=0.05)
        except queue.Empty:
            return b""

    def write(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def sim(self, **kw):
        self.write((json.dumps({"type": "sim", **kw}) + "\n").encode())

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def wait_for(pred, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return False


def events_until(hal, etype, timeout=2.0, ctl=None):
    seen = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ev = hal.wait_event(timeout=0.05)
        if ev:
            seen.append(ev)
            if ctl:
                ctl.handle(ev)
            if ev.type is etype:
                return seen
    raise AssertionError(f"no {etype} within {timeout}s; saw {[e.type.value for e in seen]}")


@pytest.fixture
def rig(fw_sim):
    port = SimPort(fw_sim)
    hal = RealHAL(CFG, port=port)
    assert hal.wait_for_link(2.0)
    yield port, hal
    hal.close()
    port.close()


def test_unlock_and_firmware_relock(rig):
    port, hal = rig
    assert hal.unlock(0.4, reason="TEST") == 0.4
    assert port.outputs["latch"] is True
    events_until(hal, EventType.LATCH_LOCKED, timeout=1.5)   # firmware timer, not the Pi's
    assert port.outputs["latch"] is False


def test_firmware_clamps_long_unlock(fw_sim):
    port = SimPort(fw_sim)
    try:
        port.write(b'{"type":"heartbeat"}\n')
        port.write(b'{"type":"command","cmd":"UNLOCK","duration_s":3600,"request_id":"a"}\n')
        assert wait_for(lambda: port.outputs["latch"])
        t0 = time.monotonic()
        while time.monotonic() - t0 < 12 and port.outputs["latch"]:
            port.write(b'{"type":"heartbeat"}\n')            # keep the link alive
            time.sleep(0.2)
        assert not port.outputs["latch"]
        assert 9.5 < time.monotonic() - t0 < 11.5             # firmware max is 10 s
    finally:
        port.close()


def test_silent_pi_makes_firmware_lock(fw_sim):
    port = SimPort(fw_sim)
    try:
        port.write(b'{"type":"heartbeat"}\n')
        port.write(b'{"type":"command","cmd":"UNLOCK","duration_s":10,"request_id":"a"}\n')
        assert wait_for(lambda: port.outputs["latch"])
        t0 = time.monotonic()
        assert wait_for(lambda: not port.outputs["latch"], timeout=3.0)  # no heartbeats sent
        assert 1.3 < time.monotonic() - t0 < 2.5               # firmware link timeout 1.5 s
        port.write(b'{"type":"command","cmd":"UNLOCK","duration_s":10,"request_id":"b"}\n')
        time.sleep(0.2)
        assert not port.outputs["latch"]                       # rejected until a heartbeat
    finally:
        port.close()


def test_sensors_and_tamper(rig):
    port, hal = rig
    port.sim(weight_g=1500)
    ev = events_until(hal, EventType.PACKAGE_PLACED)[-1]
    assert ev.data["weight_g"] > 200
    port.sim(door_open=True)                                   # while locked
    seen = [e.type for e in events_until(hal, EventType.TAMPER_DETECTED)]
    assert EventType.DOOR_OPENED in seen
    port.sim(door_open=False)
    events_until(hal, EventType.TAMPER_CLEARED)


def test_keypad_pin_unlocks_through_controller(rig):
    port, hal = rig
    store = CredentialStore(":memory:", iterations=1000)
    ctl = Controller(hal, store, unlock_s=1.0)
    store.create("retrieval", pin="482193")
    port.sim(keys="000000#")
    ev = events_until(hal, EventType.PIN_ENTERED, ctl=ctl)[-1]
    time.sleep(0.2)
    assert not port.outputs["latch"]
    port.sim(keys="482193#")
    events_until(hal, EventType.LATCH_UNLOCKED, ctl=ctl)
    assert port.outputs["latch"] is True
    assert [a["reason"] for a in store.recent_attempts()] == ["ok", "unknown"]
    store.close()
