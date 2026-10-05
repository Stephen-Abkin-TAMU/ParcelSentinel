"""Edge configuration: YAML file for settings, .env / environment for secrets.

Load order: config/edge.yaml (or $PS_CONFIG) -> .env (or $PS_ENV_FILE) -> process environment.
SIM=1 forces every hardware backend to its simulated version.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO_ROOT / "config" / "edge.yaml"
Level = Literal["low", "high"]


class GpioConfig(BaseModel):
    pir: int = 17
    beam: int = 27
    reed: int = 22
    latch: int = 23
    keypad_rows: list[int] = [5, 6, 13, 19]
    keypad_cols: list[int] = [12, 16, 26]
    beam_broken_level: Level = "low"
    reed_closed_level: Level = "low"
    pir_active_level: Level = "high"
    latch_active_high: bool = True
    debounce_s: float = 0.05


class LatchConfig(BaseModel):
    pulse_s: float = 5.0
    max_pulse_s: float = 10.0

    @model_validator(mode="after")
    def _clamp(self) -> LatchConfig:
        self.max_pulse_s = min(self.max_pulse_s, 10.0)
        self.pulse_s = max(0.5, min(self.pulse_s, self.max_pulse_s))
        return self


class KeypadConfig(BaseModel):
    layout: list[str] = ["123", "456", "789", "*0#"]
    delivery_key: str = "#"
    confirm_key: str = "*"
    pin_min_len: int = 4
    pin_max_len: int = 6
    entry_timeout_s: float = 10.0
    max_failures: int = 5
    lockout_s: float = 60.0
    scan_settle_s: float = 0.001

    @model_validator(mode="after")
    def _check(self) -> KeypadConfig:
        keys = "".join(self.layout)
        for k in (self.delivery_key, self.confirm_key):
            if k not in keys:
                raise ValueError(f"key {k!r} not in keypad layout")
        if self.delivery_key == self.confirm_key:
            raise ValueError("delivery_key and confirm_key must differ")
        return self


class CameraConfig(BaseModel):
    backend: Literal["reolink", "sim"] = "reolink"
    host: str = ""
    user: str = ""
    password: SecretStr = SecretStr("")
    rtsp_port: int = 554
    sub_path: str = "h264Preview_01_sub"
    main_path: str = "h264Preview_01_main"
    rtsp_transport: Literal["tcp", "udp"] = "tcp"
    stream_latency_s: float = 0.0
    http_api_enabled: bool = False
    http_scheme: Literal["http", "https"] = "http"
    http_port: int = 80
    ai_trigger_enabled: bool = False
    ai_poll_s: float = 1.0
    sim_fixture: str = "tests/fixtures/scene.mp4"


class CaptureConfig(BaseModel):
    segment_s: float = 2.0
    buffer_retention_s: float = 120.0
    preroll_s: float = 5.0
    max_clip_s: float = 30.0
    reencode_sub: bool = True
    record_main: bool = False
    reconnect_min_s: float = 1.0
    reconnect_max_s: float = 30.0
    stall_timeout_s: float = 10.0


class FramesConfig(BaseModel):
    count: int = Field(8, ge=1, le=20)
    width: int = 640
    jpeg_quality: int = 4


class VisionConfig(BaseModel):
    provider: Literal["anthropic", "stub"] = "anthropic"
    model: str = "claude-opus-5-5"
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    max_tokens: int = 4096
    timeout_s: float = 30.0
    retries: int = 1
    use_fallbacks: bool = True
    api_key: SecretStr = SecretStr("")


class EventConfig(BaseModel):
    idle_end_s: float = 5.0
    max_event_s: float = 60.0


class UplinkConfig(BaseModel):
    base_url: str = ""
    device_token: SecretStr = SecretStr("")
    timeout_s: float = 20.0
    backoff_min_s: float = 2.0
    backoff_max_s: float = 300.0


class EdgeConfig(BaseModel):
    sim: bool = False
    data_dir: str = "var"
    device_id: str = "pi-01"
    gpio: GpioConfig = GpioConfig()
    latch: LatchConfig = LatchConfig()
    keypad: KeypadConfig = KeypadConfig()
    camera: CameraConfig = CameraConfig()
    capture: CaptureConfig = CaptureConfig()
    frames: FramesConfig = FramesConfig()
    vision: VisionConfig = VisionConfig()
    event: EventConfig = EventConfig()
    uplink: UplinkConfig = UplinkConfig()

    @field_validator("device_id")
    @classmethod
    def _device_id(cls, v: str) -> str:
        if not v or len(v) > 64:
            raise ValueError("device_id must be 1-64 chars")
        return v

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        return p if p.is_absolute() else REPO_ROOT / p

    def resolve(self, path: str) -> Path:
        p = Path(path)
        return p if p.is_absolute() else REPO_ROOT / p


def parse_env_file(path: Path) -> dict[str, str]:
    """Minimal .env parser: KEY=VALUE lines, # comments, optional quotes."""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key] = value
    return out


def _truthy(v: str | None) -> bool:
    return (v or "").strip().lower() in {"1", "true", "yes", "on"}


def load_config(
    path: str | Path | None = None,
    env: dict[str, str] | None = None,
    overrides: dict | None = None,
) -> EdgeConfig:
    """Build the config. `env` defaults to .env merged with os.environ (os.environ wins)."""
    if env is None:
        env_file = Path(os.environ.get("PS_ENV_FILE", REPO_ROOT / ".env"))
        env = {**parse_env_file(env_file), **os.environ}
    cfg_path = Path(path or env.get("PS_CONFIG") or DEFAULT_CONFIG)
    data = yaml.safe_load(cfg_path.read_text()) if cfg_path.exists() else {}
    data = data or {}

    def section(name: str) -> dict:
        data.setdefault(name, {})
        return data[name]

    secrets = {
        ("camera", "host"): "CAM_HOST",
        ("camera", "user"): "CAM_USER",
        ("camera", "password"): "CAM_PASS",
        ("uplink", "base_url"): "API_BASE_URL",
        ("uplink", "device_token"): "DEVICE_TOKEN",
        ("vision", "api_key"): "ANTHROPIC_API_KEY",
    }
    for (sec, key), var in secrets.items():
        if env.get(var):
            section(sec)[key] = env[var]
    if env.get("PS_DATA_DIR"):
        data["data_dir"] = env["PS_DATA_DIR"]
    if env.get("PS_DEVICE_ID"):
        data["device_id"] = env["PS_DEVICE_ID"]

    for key, value in (overrides or {}).items():
        if isinstance(value, dict):
            section(key).update(value)
        else:
            data[key] = value

    if _truthy(env.get("SIM")):
        data["sim"] = True
    if data.get("sim"):
        section("camera")["backend"] = "sim"
        section("vision")["provider"] = "stub"
    return EdgeConfig.model_validate(data)
