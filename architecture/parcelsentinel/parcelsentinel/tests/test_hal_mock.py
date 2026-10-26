import time

import pytest

from hal import EventType, HardwareConfig
from hal.mock import MockHAL


def drain(hal):
    out = []
    while (ev := hal.wait_event(timeout=0.05)) is not None:
        out.append(ev.type)
    return out


def test_starts_locked():
    with MockHAL() as hal:
        assert not hal.latch_is_unlocked()
        assert hal.link_up()
        assert drain(hal) == []


def test_unlock_auto_relocks():
    with MockHAL(HardwareConfig(max_unlock_s=1.0)) as hal:
        assert hal.unlock(0.1) == 0.1
        assert hal.latch_is_unlocked()
        time.sleep(0.25)
        assert not hal.latch_is_unlocked()
        assert drain(hal) == [EventType.LATCH_UNLOCKED, EventType.LATCH_LOCKED]


def test_unlock_is_clamped():
    with MockHAL(HardwareConfig(max_unlock_s=0.2)) as hal:
        assert hal.unlock(60) == 0.2


def test_events_only_on_change():
    with MockHAL() as hal:
        hal.simulate_door(True)
        hal.simulate_door(True)
        hal.simulate_door(False)
        # Opening while locked is tamper (same rule as the firmware).
        assert drain(hal) == [EventType.DOOR_OPENED, EventType.TAMPER_DETECTED,
                              EventType.DOOR_CLOSED, EventType.TAMPER_CLEARED]


def test_authorized_opening_is_not_tamper():
    with MockHAL() as hal:
        hal.unlock(1)
        hal.simulate_door(True)
        assert drain(hal) == [EventType.LATCH_UNLOCKED, EventType.DOOR_OPENED]
        assert not hal.tamper()


def test_package_events_carry_weight():
    with MockHAL() as hal:
        hal.simulate_package(True, 2300)
        ev = hal.wait_event(timeout=0.1)
        assert ev.type is EventType.PACKAGE_PLACED and ev.data == {"weight_g": 2300}
        assert hal.package_present() and hal.weight_g() == 2300
        hal.simulate_package(False)
        assert drain(hal) == [EventType.PACKAGE_REMOVED]


def test_pin_entered_event():
    with MockHAL() as hal:
        hal.simulate_pin("4821")
        ev = hal.wait_event(timeout=0.1)
        assert ev.type is EventType.PIN_ENTERED and ev.data == {"pin": "4821"}


def test_link_loss_locks_and_rejects_unlock():
    with MockHAL() as hal:
        hal.unlock(5)
        hal.simulate_link(False)
        assert hal.unlock(1) == 0.0          # not confirmed -> stays locked
        hal.simulate_link(True)
        assert not hal.latch_is_unlocked()   # firmware locked during the outage
        assert drain(hal) == [EventType.LATCH_UNLOCKED, EventType.LINK_LOST,
                              EventType.LINK_RESTORED, EventType.LATCH_LOCKED]


def test_close_locks_latch():
    hal = MockHAL()
    hal.unlock(5)
    hal.close()
    assert not hal.latch_is_unlocked()


def test_unlock_after_close_raises():
    hal = MockHAL()
    hal.close()
    try:
        hal.unlock(1)
    except RuntimeError:
        return
    raise AssertionError("expected RuntimeError")


def test_delivery_scenario_event_order():
    with MockHAL() as hal:
        hal.play_delivery_scenario(step_s=0.01).join(timeout=1)
        assert drain(hal) == [EventType.LATCH_UNLOCKED, EventType.DOOR_OPENED,
                              EventType.PACKAGE_PLACED, EventType.DOOR_CLOSED]


def test_calibration_commands():
    with MockHAL() as hal:
        hal.tare()
        hal.calibrate(1000, step=1)
        hal.calibrate(1000, step=2)
        with pytest.raises(ValueError):
            hal.calibrate(0, step=1)
        with pytest.raises(ValueError):
            hal.calibrate(1000, step=3)
