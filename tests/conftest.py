import pytest
from argon2 import PasswordHasher
from gpiozero import Device
from gpiozero.pins.mock import MockFactory

from edge.access.pin import PinStore

TEST_PIN = "4826"  # test-only PIN; real PINs are set on the device with edge.tools.set_pin


@pytest.fixture
def mock_gpio():
    """Fresh gpiozero MockFactory for each test."""
    old = Device.pin_factory
    Device.pin_factory = MockFactory()
    yield Device.pin_factory
    Device.pin_factory.reset()
    Device.pin_factory = old


@pytest.fixture
def fast_hasher():
    # Cheap argon2 parameters so tests stay fast. Production uses argon2-cffi defaults.
    return PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


@pytest.fixture
def pin_store(tmp_path, fast_hasher):
    store = PinStore(tmp_path / "pin.hash", hasher=fast_hasher)
    store.set_pin(TEST_PIN)
    return store
