"""Reolink Lumus Pro access: RTSP stream sources for ffmpeg, optional HTTP API, and sim stand-ins.

The Lumus Pro is a Wi-Fi network camera (no CSI, no Picamera2). RTSP is the primary path. Every
path, port and the HTTP API itself are VERIFY ON ARRIVAL and therefore come from config.
Camera credentials are never logged: use redact() on anything that may contain a URL.
"""

from __future__ import annotations

import logging
import random
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import httpx

from edge.config import CameraConfig
from edge.state.model import Entry

log = logging.getLogger(__name__)


def rtsp_url(cfg: CameraConfig, stream: str = "sub") -> str:
    path = cfg.sub_path if stream == "sub" else cfg.main_path
    user = quote(cfg.user, safe="")
    pw = quote(cfg.password.get_secret_value(), safe="")
    auth = f"{user}:{pw}@" if user else ""
    return f"rtsp://{auth}{cfg.host}:{cfg.rtsp_port}/{path.lstrip('/')}"


def redact(text: str, cfg: CameraConfig) -> str:
    secret = cfg.password.get_secret_value()
    if secret:
        text = text.replace(quote(secret, safe=""), "***").replace(secret, "***")
    return text


class StreamSource(Protocol):
    name: str

    def ffmpeg_input(self, stream: str = "sub") -> list[str]: ...
    def describe(self) -> str: ...


class ReolinkRtspSource:
    name = "reolink"

    def __init__(self, cfg: CameraConfig) -> None:
        self.cfg = cfg

    def ffmpeg_input(self, stream: str = "sub") -> list[str]:
        # -timeout is the RTSP socket timeout in microseconds; a dead stream makes ffmpeg exit so the
        # recorder can reconnect with backoff.
        return ["-rtsp_transport", self.cfg.rtsp_transport, "-timeout", "5000000", "-i", rtsp_url(self.cfg, stream)]

    def describe(self) -> str:
        return redact(rtsp_url(self.cfg, "sub"), self.cfg)


class FileReplaySource:
    """Sim camera: replays a video file in real time, looping forever, as if it were a live stream."""

    name = "sim"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def ffmpeg_input(self, stream: str = "sub") -> list[str]:
        return ["-re", "-stream_loop", "-1", "-i", str(self.path)]

    def describe(self) -> str:
        return f"file:{self.path.name}"


class ReolinkHttpApi:
    """Optional Reolink HTTP API (/cgi-bin/api.cgi). VERIFY ON ARRIVAL: commands and JSON shapes
    below follow Reolink's published API pattern but must be confirmed on the Lumus Pro firmware."""

    def __init__(self, cfg: CameraConfig, client: httpx.Client | None = None) -> None:
        self.cfg = cfg
        self.base = f"{cfg.http_scheme}://{cfg.host}:{cfg.http_port}/cgi-bin/api.cgi"
        # Reolink cameras ship self-signed certs; HTTPS here is only link encryption on the LAN.
        self.client = client or httpx.Client(timeout=5.0, verify=False)

    def _auth(self) -> dict[str, str]:
        return {"user": self.cfg.user, "password": self.cfg.password.get_secret_value()}

    def _cmd(self, cmd: str, param: dict) -> dict:
        r = self.client.post(
            self.base, params={"cmd": cmd, **self._auth()}, json=[{"cmd": cmd, "action": 0, "param": param}]
        )
        r.raise_for_status()
        body = r.json()
        item = body[0] if isinstance(body, list) and body else {}
        if item.get("code") != 0:
            raise RuntimeError(f"camera API {cmd} failed: code={item.get('code')}")
        return item.get("value", {})

    def snapshot(self) -> bytes:
        r = self.client.get(
            self.base, params={"cmd": "Snap", "channel": 0, "rs": f"{random.getrandbits(32):x}", **self._auth()}
        )
        r.raise_for_status()
        if not r.headers.get("content-type", "").startswith("image/"):
            raise RuntimeError("camera snapshot did not return an image")
        return r.content

    def person_detected(self) -> bool:
        value = self._cmd("GetAiState", {"channel": 0})
        people = value.get("people") or value.get("person") or {}
        return bool(people.get("alarm_state"))

    def motion_detected(self) -> bool:
        return bool(self._cmd("GetMdState", {"channel": 0}).get("state"))


class CameraTrigger:
    """Polls the camera's own person detection as an EXTRA trigger (never replaces the Pi's sensors)."""

    def __init__(self, api: ReolinkHttpApi, poll_s: float) -> None:
        self.api = api
        self.poll_s = poll_s
        self._next = 0.0
        self._last = False
        self._errors = 0

    def poll(self, now: float) -> list[Entry]:
        if now < self._next:
            return []
        self._next = now + self.poll_s
        try:
            person = self.api.person_detected()
            self._errors = 0
        except Exception as exc:  # camera is optional: never let it break the loop
            self._errors += 1
            if self._errors in (1, 10, 100):
                log.warning("camera AI poll failed (%s): %s", self._errors, type(exc).__name__)
            self._next = now + min(60.0, self.poll_s * (2 ** min(self._errors, 6)))
            return []
        rising = person and not self._last
        self._last = person
        return [Entry(now, "camera", "person")] if rising else []


class SimCameraTrigger:
    def __init__(self) -> None:
        self._queue: list[Entry] = []

    def fire(self, now: float) -> None:
        self._queue.append(Entry(now, "camera", "person"))

    def poll(self, now: float) -> list[Entry]:
        out, self._queue = self._queue, []
        return out
