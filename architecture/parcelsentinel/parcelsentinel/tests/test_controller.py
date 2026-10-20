import time

import pytest

from auth import CredentialStore
from controller.app import Controller
from hal import EventType
from hal.mock import MockHAL


@pytest.fixture
def rig():
    hal = MockHAL()
    store = CredentialStore(":memory:", iterations=1000)
    ctl = Controller(hal, store, unlock_s=0.3)
    yield hal, store, ctl
    hal.close()
    store.close()


def pump(hal, ctl, seconds=0.2):
    """Run the controller loop briefly; return the event types it saw."""
    seen = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        ev = hal.wait_event(timeout=0.02)
        if ev:
            seen.append(ev.type)
            ctl.handle(ev)
    return seen


def test_valid_retrieval_pin_unlocks(rig):
    hal, store, ctl = rig
    pin, _ = store.create("retrieval")
    hal.simulate_pin(pin)
    seen = pump(hal, ctl)
    assert EventType.LATCH_UNLOCKED in seen and hal.latch_is_unlocked()
    pump(hal, ctl, 0.4)
    assert not hal.latch_is_unlocked()        # relocked after unlock_s


def test_wrong_pin_stays_locked_and_beeps(rig):
    hal, store, ctl = rig
    store.create("retrieval", pin="4821")
    hal.simulate_pin("4822")
    pump(hal, ctl)
    assert not hal.latch_is_unlocked() and hal.beep_count == 1


def test_delivery_pin_refused_when_package_present(rig):
    hal, store, ctl = rig
    pin, _ = store.create("delivery")
    hal.simulate_package(True, 900)
    hal.simulate_pin(pin)
    pump(hal, ctl)
    assert not hal.latch_is_unlocked()
    hal.simulate_package(False)
    hal.simulate_pin(pin)
    pump(hal, ctl)
    assert hal.latch_is_unlocked()


def test_lockout_blocks_correct_pin(rig):
    hal, store, ctl = rig
    pin, _ = store.create("retrieval", pin="482193")
    for _ in range(5):
        hal.simulate_pin("000000")
    hal.simulate_pin(pin)
    pump(hal, ctl, 0.3)
    assert not hal.latch_is_unlocked()
    assert store.locked_out_until() is not None


def test_tamper_sounds_alarm(rig):
    hal, store, ctl = rig
    hal.simulate_door(True)                   # opened while locked
    seen = pump(hal, ctl)
    assert EventType.TAMPER_DETECTED in seen and hal.beep_count == 1


def test_pin_never_logged(rig, caplog):
    hal, store, ctl = rig
    pin, _ = store.create("retrieval", pin="736251")
    caplog.set_level("DEBUG")
    hal.simulate_pin("736251")
    hal.simulate_pin("999111")
    pump(hal, ctl)
    assert "736251" not in caplog.text and "999111" not in caplog.text


def test_demo_scenario_end_to_end(rig):
    hal, store, ctl = rig
    ctl.unlock_s = 2.0
    store.create("delivery", pin="246810")
    store.create("retrieval", pin="135790")
    hal.play_delivery_scenario(step_s=0.1, delivery_pin="246810", retrieval_pin="135790")
    seen = pump(hal, ctl, 1.5)
    assert EventType.TAMPER_DETECTED not in seen
    assert [e for e in seen if e in (EventType.PACKAGE_PLACED, EventType.PACKAGE_REMOVED)] == \
        [EventType.PACKAGE_PLACED, EventType.PACKAGE_REMOVED]
    assert [a["reason"] for a in store.recent_attempts()] == ["ok", "ok"]
