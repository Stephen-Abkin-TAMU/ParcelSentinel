from edge.config import GpioConfig
from edge.hal.sensors import GpioSensors, SensorPoller, SimSensorRig


def test_gpio_sensors_follow_configured_polarity(mock_gpio):
    cfg = GpioConfig()
    sensors = GpioSensors(cfg)
    rig = SimSensorRig(cfg)
    rig.set_package(False)
    rig.set_lid(True)
    rig.set_motion(False)
    assert sensors.read().package_present is False
    assert sensors.read().lid_closed is True
    rig.set_package(True)
    rig.set_motion(True)
    r = sensors.read()
    assert r.package_present and r.motion
    # beam broken = low by default
    assert mock_gpio.pin(cfg.beam).state == 0


def test_inverted_polarity(mock_gpio):
    cfg = GpioConfig(beam_broken_level="high", reed_closed_level="high")
    sensors = GpioSensors(cfg)
    rig = SimSensorRig(cfg)
    rig.set_package(True)
    rig.set_lid(False)
    assert mock_gpio.pin(cfg.beam).state == 1
    assert sensors.read().package_present is True
    assert sensors.read().lid_closed is False


def test_poller_debounces_and_emits_entries(mock_gpio):
    cfg = GpioConfig(debounce_s=0.05)
    sensors = GpioSensors(cfg)  # create devices first: setting the pull resets mock pin levels
    rig = SimSensorRig(cfg)
    rig.set_lid(True)
    rig.set_package(False)
    poller = SensorPoller(sensors, cfg.debounce_s)
    rig.set_lid(False)
    assert poller.poll(10.00) == []          # first sighting
    rig.set_lid(True)
    assert poller.poll(10.02) == []          # bounced back: nothing
    rig.set_lid(False)
    assert poller.poll(10.03) == []
    entries = poller.poll(10.09)
    assert [(e.kind, e.value) for e in entries] == [("lid", "open")]
    assert poller.poll(10.20) == []
