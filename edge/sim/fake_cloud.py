"""In-process stand-in for the Worker's device API, plus a transport that simulates network loss."""

from __future__ import annotations

import json

import httpx

from edge.uplink.record import validate_record


class NetworkGate(httpx.BaseTransport):
    """Wraps a transport; raises ConnectError while the simulated network is down."""

    def __init__(self, inner: httpx.BaseTransport, state: dict) -> None:
        self.inner = inner
        self.state = state

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if not self.state["up"]:
            raise httpx.ConnectError("simulated network outage", request=request)
        return self.inner.handle_request(request)


class FakeWorker:
    """Validates records with the shared schema exactly like the real Worker, and remembers arrivals."""

    def __init__(self, token: str) -> None:
        self.token = token
        self.events: list[dict] = []
        self.media: dict[str, int] = {}

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, req: httpx.Request) -> httpx.Response:
        if req.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"error": "device_auth_required"})
        path = req.url.path
        if req.method == "PUT" and path.startswith("/api/device/media/"):
            _, _, _, _, event_id, name = path.split("/")
            self.media[f"events/{event_id}/{name}"] = len(req.content)
            return httpx.Response(201, json={"stored": True})
        if req.method == "POST" and path == "/api/device/events":
            rec = json.loads(req.content)
            try:
                validate_record(rec)
            except ValueError as exc:
                return httpx.Response(422, json={"error": "invalid_event", "message": str(exc)})
            if any(e["event_id"] == rec["event_id"] for e in self.events):
                return httpx.Response(200, json={"duplicate": True})
            self.events.append(rec)
            return httpx.Response(201, json={"stored": True})
        return httpx.Response(404, json={"error": "not_found"})
