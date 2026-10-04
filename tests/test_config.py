from pathlib import Path

from edge.config import DEFAULT_CONFIG, load_config, parse_env_file


def test_default_yaml_loads():
    cfg = load_config(DEFAULT_CONFIG, env={})
    assert cfg.sim is False
    assert cfg.gpio.latch == 23
    assert cfg.latch.pulse_s == 5.0
    assert cfg.camera.sub_path == "h264Preview_01_sub"


def test_sim_forces_sim_backends():
    cfg = load_config(DEFAULT_CONFIG, env={"SIM": "1"})
    assert cfg.sim
    assert cfg.camera.backend == "sim"
    assert cfg.vision.provider == "stub"


def test_secrets_come_from_env_and_are_hidden():
    cfg = load_config(DEFAULT_CONFIG, env={"CAM_PASS": "hunter2", "DEVICE_TOKEN": "zq-secret-zq"})
    assert cfg.camera.password.get_secret_value() == "hunter2"
    assert "hunter2" not in repr(cfg)
    assert "zq-secret-zq" not in str(cfg.uplink)


def test_latch_pulse_is_clamped():
    cfg = load_config(DEFAULT_CONFIG, env={}, overrides={"latch": {"pulse_s": 30, "max_pulse_s": 99}})
    assert cfg.latch.max_pulse_s == 10.0
    assert cfg.latch.pulse_s == 10.0


def test_env_file_parser(tmp_path: Path):
    f = tmp_path / ".env"
    f.write_text("# comment\nA=1\nexport B='two'\nC=\"three\"\nbad line\n")
    assert parse_env_file(f) == {"A": "1", "B": "two", "C": "three"}
