import pytest

from edge.access import build_access_controller
from edge.access.keypad import MatrixKeypad
from edge.config import load_config
from edge.state.model import Entry
from tests.conftest import TEST_PIN


@pytest.fixture
def cfg():
    return load_config(env={"SIM": "1"})


class Box:
    def __init__(self):
        self.package = False
        self.log: list[Entry] = []


@pytest.fixture
def setup(mock_gpio, cfg, pin_store):
    box = Box()
    ac = build_access_controller(cfg, pin_store, lambda: box.package, box.log.append)
    yield ac, box, mock_gpio.pin(cfg.gpio.latch)
    ac.close()


def kinds(log):
    return [(e.kind, e.value) for e in log]


def type_keys(ac, keys, t):
    for k in keys:
        ac.handle_key(k, t)


def test_latch_pin_idles_low(setup):
    ac, _, latch_pin = setup
    assert latch_pin.state == 0
    assert not ac.latch_released


def test_delivery_key_when_empty_pulses_latch(setup, cfg):
    ac, box, latch_pin = setup
    ac.handle_key("#", 100.0)
    assert kinds(box.log) == [("delivery_key", "accepted"), ("latch", "released")]
    assert latch_pin.state == 1
    ac.update(100.0 + cfg.latch.pulse_s - 0.1)
    assert latch_pin.state == 1
    ac.update(100.0 + cfg.latch.pulse_s)
    assert latch_pin.state == 0
    assert kinds(box.log)[-1] == ("latch", "engaged")


def test_delivery_key_when_full_does_nothing(setup):
    ac, box, latch_pin = setup
    box.package = True
    ac.handle_key("#", 100.0)
    assert kinds(box.log) == [("delivery_key", "rejected")]
    assert latch_pin.state == 0


def test_valid_pin_releases(setup):
    ac, box, latch_pin = setup
    box.package = True
    type_keys(ac, TEST_PIN + "*", 100.0)
    assert kinds(box.log) == [("pin", "valid"), ("latch", "released")]
    assert latch_pin.state == 1


def test_wrong_pin_and_lockout(setup, cfg):
    ac, box, latch_pin = setup
    box.package = True
    for i in range(cfg.keypad.max_failures):
        type_keys(ac, "0000*", 100.0 + i)
    assert kinds(box.log).count(("pin", "invalid")) == 5
    assert ("lockout", "started") in kinds(box.log)
    assert ac.locked_out
    # The correct PIN is rejected during lockout
    type_keys(ac, TEST_PIN + "*", 110.0)
    assert kinds(box.log)[-1] == ("pin", "rejected_locked_out")
    assert latch_pin.state == 0
    # After lockout the correct PIN works again
    ac.update(104.0 + cfg.keypad.lockout_s)
    assert kinds(box.log)[-1] == ("lockout", "ended")
    type_keys(ac, TEST_PIN + "*", 200.0)
    assert kinds(box.log)[-2:] == [("pin", "valid"), ("latch", "released")]


def test_delivery_key_rejected_during_lockout(setup, cfg):
    ac, box, latch_pin = setup
    box.package = True
    for i in range(cfg.keypad.max_failures):
        type_keys(ac, "0000*", 100.0 + i)
    box.package = False
    ac.handle_key("#", 106.0)
    assert kinds(box.log)[-1] == ("delivery_key", "rejected")
    assert latch_pin.state == 0


def test_digits_are_never_logged(setup):
    ac, box, _ = setup
    type_keys(ac, "9137*", 100.0)
    type_keys(ac, TEST_PIN + "*", 101.0)
    for e in box.log:
        assert not any(ch.isdigit() for ch in e.value)


def test_too_long_pin_fails(setup):
    ac, box, latch_pin = setup
    type_keys(ac, TEST_PIN + "123*", 100.0)
    assert kinds(box.log) == [("pin", "invalid")]
    assert latch_pin.state == 0


def test_partial_entry_times_out(setup, cfg):
    ac, box, _ = setup
    type_keys(ac, TEST_PIN[:2], 100.0)
    ac.update(100.0 + cfg.keypad.entry_timeout_s + 1)
    type_keys(ac, TEST_PIN[2:] + "*", 120.0)
    assert kinds(box.log) == [("pin", "invalid")]


def test_pulse_is_capped(mock_gpio, cfg, pin_store):
    cfg = cfg.model_copy(update={"latch": cfg.latch.model_copy(update={"pulse_s": 10.0, "max_pulse_s": 10.0})})
    log = []
    ac = build_access_controller(cfg, pin_store, lambda: False, log.append)
    ac.handle_key("#", 0.0)
    ac.update(9.9)
    assert ac.latch_released
    ac.update(10.0)
    assert not ac.latch_released
    ac.close()


def test_controller_has_no_public_unlock(setup):
    ac, _, _ = setup
    public = {n for n in dir(ac) if not n.startswith("_")}
    assert public == {"handle_key", "update", "latch_released", "locked_out", "close"}


class PressableKeypad(MatrixKeypad):
    """MatrixKeypad on MockFactory pins with a simulated pressed key wired row->col."""

    def __init__(self, factory, rows, cols, layout):
        super().__init__(rows, cols, layout, settle_s=0)
        self.factory, self.rows_pins, self.cols_pins = factory, rows, cols
        self.held: str | None = None

    def _select_row(self, i):
        super()._select_row(i)
        for c, pin in enumerate(self.cols_pins):
            pressed = self.held is not None and self.layout[i][c] == self.held
            self.factory.pin(pin).drive_low() if pressed else self.factory.pin(pin).drive_high()

    def _release_row(self, i):
        super()._release_row(i)
        for pin in self.cols_pins:
            self.factory.pin(pin).drive_high()


def test_matrix_keypad_scan_and_debounce(mock_gpio, cfg):
    kp = PressableKeypad(mock_gpio, cfg.gpio.keypad_rows, cfg.gpio.keypad_cols, cfg.keypad.layout)
    assert kp.poll(0) == []
    kp.held = "5"
    assert kp.poll(0.02) == []        # first sighting
    assert kp.poll(0.04) == ["5"]     # confirmed
    assert kp.poll(0.06) == []        # still held: reported once
    kp.held = None
    kp.poll(0.08)
    kp.poll(0.10)
    kp.held = "#"
    kp.poll(0.12)
    assert kp.poll(0.14) == ["#"]
    kp.close()
