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


def test_delivery_pins_unlock_an_occupied_box(rig):
    hal, store, ctl = rig
    first, _ = store.create("delivery")
    second, _ = store.create("delivery")
    hal.simulate_package(True, 900)            # an earlier delivery is still inside
    hal.simulate_pin(first)
    pump(hal, ctl)
    assert hal.latch_is_unlocked()
    pump(hal, ctl, 0.4)
    assert not hal.latch_is_unlocked()
    hal.simulate_pin(second)
    pump(hal, ctl)
    assert hal.latch_is_unlocked()
    assert [a["reason"] for a in store.recent_attempts()] == ["ok", "ok"]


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


# ---- automatic door close (winch) --------------------------------------------

class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def auto_rig():
    hal = MockHAL()
    store = CredentialStore(":memory:", iterations=1000)
    clock = FakeClock()
    ctl = Controller(hal, store, unlock_s=0.3, auto_close_s=10.0, clock=clock)
    yield hal, ctl, clock
    hal.close()
    store.close()


def run(hal, ctl, seconds=0.1):
    """Pump events and tick the controller for `seconds` of real time."""
    seen = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        ev = hal.wait_event(timeout=0.02)
        if ev:
            seen.append(ev)
            ctl.handle(ev)
        ctl.tick()
    return seen


def test_door_closes_10s_after_package_placed(auto_rig):
    hal, ctl, clock = auto_rig
    hal.unlock(5, reason="TEST")
    hal.simulate_door(True)
    hal.simulate_package(True, 1500)
    hal.lock()
    run(hal, ctl)
    clock.t += 9.9
    run(hal, ctl)
    assert hal.close_door_count == 0 and hal.door_is_open()
    clock.t += 0.2
    seen = run(hal, ctl, 0.6)                  # mock reel-in 0.2 s + pay-out 0.2 s
    assert hal.close_door_count == 1
    assert not hal.door_is_open() and hal.winch_state() == "IDLE"
    winch = [e.data["winch"] for e in seen if e.type is EventType.WINCH_STATE]
    assert winch == ["CLOSING", "PAYING_OUT", "IDLE"]
    assert not hal.latch_is_unlocked()         # the winch never touches the latch


def test_door_closes_after_package_removed(auto_rig):
    hal, ctl, clock = auto_rig
    hal.simulate_package(True, 1500)           # delivered earlier, door closed
    run(hal, ctl)
    hal.unlock(5, reason="TEST")
    hal.simulate_door(True)
    hal.lock()
    run(hal, ctl)
    clock.t += 6
    hal.simulate_package(False)                # removal restarts the countdown
    run(hal, ctl)
    clock.t += 9.9
    run(hal, ctl)
    assert hal.close_door_count == 0
    clock.t += 0.2
    run(hal, ctl, 0.6)
    assert hal.close_door_count == 1 and not hal.door_is_open()


def test_repeated_deliveries_each_close_the_door(auto_rig):
    hal, ctl, clock = auto_rig
    hal.simulate_package(True, 1500)           # first package already inside
    run(hal, ctl)
    for n in range(1, 4):                      # three more couriers, flag stays "present"
        hal.unlock(5, reason="TEST")
        hal.simulate_door(True)
        hal.lock()
        run(hal, ctl)
        clock.t += 9.9
        run(hal, ctl)
        assert hal.close_door_count == n - 1
        clock.t += 0.2
        run(hal, ctl, 0.6)
        assert hal.close_door_count == n and not hal.door_is_open()
    assert hal.package_present()


def test_closing_by_hand_cancels_auto_close(auto_rig):
    hal, ctl, clock = auto_rig
    hal.simulate_door(True)
    hal.simulate_package(True, 1500)
    run(hal, ctl)
    clock.t += 5
    hal.simulate_door(False)
    run(hal, ctl)
    clock.t += 20
    run(hal, ctl)
    assert hal.close_door_count == 0


def test_no_auto_close_when_door_already_closed(auto_rig):
    hal, ctl, clock = auto_rig
    hal.simulate_package(True, 1500)           # door closed: nothing to do
    run(hal, ctl)
    clock.t += 20
    run(hal, ctl)
    assert hal.close_door_count == 0


def test_auto_close_waits_for_latch_relock(auto_rig):
    hal, ctl, clock = auto_rig
    hal.unlock(10, reason="TEST")
    hal.simulate_door(True)
    hal.simulate_package(True, 1500)
    run(hal, ctl)
    clock.t += 11
    run(hal, ctl)
    assert hal.close_door_count == 0           # latch still energized
    hal.lock()
    run(hal, ctl, 0.6)
    assert hal.close_door_count == 1 and not hal.door_is_open()


def test_disabled_auto_close(rig):
    hal, store, ctl = rig
    ctl.auto_close_s = None
    hal.simulate_door(True)
    hal.simulate_package(True, 1500)
    pump(hal, ctl)
    ctl.tick()
    assert hal.close_door_count == 0


def test_blocked_door_reports_winch_fault(auto_rig, caplog):
    hal, ctl, clock = auto_rig
    hal.winch_blocked = True
    hal.simulate_door(True)
    hal.simulate_package(True, 1500)
    run(hal, ctl)
    clock.t += 10.1
    run(hal, ctl, 0.6)
    assert hal.winch_state() == "FAULT" and hal.door_is_open()
    assert "door winch fault" in caplog.text
    assert not hal.close_door()                # rejected until cleared
    assert hal.stop_winch()
    run(hal, ctl)
    assert hal.winch_state() == "IDLE"


def test_keypad_press_aborts_winch(auto_rig):
    hal, ctl, clock = auto_rig
    hal.winch_close_s = 1.0
    hal.simulate_door(True)
    hal.simulate_package(True, 1500)
    run(hal, ctl)
    clock.t += 10.1
    run(hal, ctl, 0.1)
    assert hal.winch_state() == "CLOSING"
    hal.simulate_pin("1")                      # someone at the keypad
    run(hal, ctl, 0.4)
    assert hal.winch_state() == "IDLE" and hal.door_is_open()


def test_star_key_stops_winch_without_payback(auto_rig):
    hal, ctl, clock = auto_rig
    hal.winch_close_s = 1.0
    hal.simulate_door(True)
    run(hal, ctl)
    clock.t += 10.1
    run(hal, ctl, 0.1)
    assert hal.winch_state() == "CLOSING"
    hal.simulate_pin("*")                      # physical stop
    run(hal, ctl, 0.1)
    assert hal.winch_state() == "IDLE"         # straight to IDLE, no PAYING_OUT
    assert hal.door_is_open()


def test_star_key_releases_line_when_winch_still(auto_rig):
    hal, ctl, clock = auto_rig
    seen = run(hal, ctl, 0.05)
    hal.simulate_pin("*")                      # winch idle, nothing typed
    seen = run(hal, ctl, 0.1)
    winch = [e.data["winch"] for e in seen if e.type is EventType.WINCH_STATE]
    assert winch[:1] == ["PAYING_OUT"]
    hal.simulate_pin("*")                      # again: stop the release
    run(hal, ctl, 0.05)
    assert hal.winch_state() == "IDLE"
    assert ctl.store.recent_attempts() == []   # never treated as a PIN attempt
