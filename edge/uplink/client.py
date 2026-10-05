"""HTTP client for the Cloudflare Worker's device API (bearer DEVICE_TOKEN)."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

log = logging.getLogger(__name__)


class RetryableUploadError(RuntimeError):
    pass


class PermanentUploadError(RuntimeError):
    pass


class CloudClient:
    def __init__(self, base_url: str, device_token: str, timeout_s: float = 20.0, transport: httpx.BaseTransport | None = None):
        if not base_url:
            raise ValueError("API_BASE_URL is not set")
        self.client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"authorization": f"Bearer {device_token}"},
            timeout=timeout_s,
            transport=transport,
        )

    def _check(self, r: httpx.Response, what: str) -> None:
        if r.is_success:
            return
        if r.status_code in (401, 403):
            # Wrong or missing device token: a config problem, never a reason to drop data.
            log.error("%s rejected with %s: check DEVICE_TOKEN", what, r.status_code)
            raise RetryableUploadError(f"{what}: HTTP {r.status_code}")
        if r.status_code in (408, 425, 429) or r.status_code >= 500:
            raise RetryableUploadError(f"{what}: HTTP {r.status_code}")
        raise PermanentUploadError(f"{what}: HTTP {r.status_code} {r.text[:200]}")

    def upload_media(self, event_id: str, name: str, path: str | Path) -> None:
        try:
            with open(path, "rb") as f:
                r = self.client.put(f"/api/device/media/{event_id}/{name}", content=f.read())
        except httpx.TransportError as exc:
            raise RetryableUploadError(f"media {name}: {type(exc).__name__}") from exc
        self._check(r, f"media {name}")

    def post_event(self, record: dict) -> None:
        try:
            r = self.client.post("/api/device/events", json=record)
        except httpx.TransportError as exc:
            raise RetryableUploadError(f"event: {type(exc).__name__}") from exc
        self._check(r, "event")
