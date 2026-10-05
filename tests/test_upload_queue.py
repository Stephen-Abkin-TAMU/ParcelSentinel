import json

import httpx

from edge.uplink.client import CloudClient
from edge.uplink.queue import UploadQueue
from edge.uplink.uploader import Uploader


def rec(n: int) -> dict:
    return {"event_id": f"event-{n:04d}-aaaa", "t_start": float(n), "t_end": float(n) + 1}


class FakeWorker:
    """Records what arrives; can be switched offline or made to return a status."""

    def __init__(self):
        self.online = True
        self.status = 201
        self.events: list[str] = []
        self.media: list[str] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        if not self.online:
            raise httpx.ConnectError("network down")
        assert req.headers["authorization"] == "Bearer tok"
        if req.method == "PUT":
            self.media.append(req.url.path)
            return httpx.Response(201, json={})
        if self.status >= 300:
            return httpx.Response(self.status, json={"error": "x"})
        self.events.append(json.loads(req.content)["event_id"])
        return httpx.Response(201, json={})

    def client(self) -> CloudClient:
        return CloudClient("https://worker.test", "tok", transport=httpx.MockTransport(self.handler))


def test_order_is_preserved_and_survives_restart(tmp_path):
    path = tmp_path / "queue.db"
    q = UploadQueue(path)
    for n in range(3):
        q.enqueue(rec(n), [], now=0)
    q.close()

    q = UploadQueue(path)  # "reboot"
    worker = FakeWorker()
    assert Uploader(q, worker.client()).drain(now=10) == 3
    assert worker.events == [rec(n)["event_id"] for n in range(3)]
    assert q.counts() == {"pending": 0, "done": 3, "dead": 0}


def test_offline_backs_off_then_drains_in_order(tmp_path):
    q = UploadQueue(tmp_path / "q.db", backoff_min_s=2, backoff_max_s=30)
    worker = FakeWorker()
    up = Uploader(q, worker.client())
    worker.online = False
    for n in range(3):
        q.enqueue(rec(n), [], now=0)
    assert up.step(0) is False
    assert q.head().attempts == 1 and q.head().next_attempt == 2
    assert up.step(1) is False            # not due yet: no attempt made
    assert q.head().attempts == 1
    up.step(2)
    up.step(6)
    assert q.head().attempts == 3 and q.head().next_attempt == 6 + 8
    worker.online = True
    assert up.drain(now=100) == 3
    assert worker.events == [rec(n)["event_id"] for n in range(3)]


def test_media_uploaded_before_event(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"\x00" * 10)
    q = UploadQueue(tmp_path / "q.db")
    r = rec(1)
    q.enqueue(r, [("clip.mp4", str(clip)), ("frame_00.jpg", str(tmp_path / "missing.jpg"))], now=0)
    worker = FakeWorker()
    Uploader(q, worker.client()).drain(1)
    assert worker.media == [f"/api/device/media/{r['event_id']}/clip.mp4"]
    assert worker.events == [r["event_id"]]


def test_permanent_rejection_does_not_block_queue(tmp_path):
    q = UploadQueue(tmp_path / "q.db")
    worker = FakeWorker()
    up = Uploader(q, worker.client())
    q.enqueue(rec(1), [], now=0)
    q.enqueue(rec(2), [], now=0)
    worker.status = 422
    up.step(0)
    worker.status = 201
    up.drain(0)
    assert worker.events == [rec(2)["event_id"]]
    assert q.counts()["dead"] == 1


def test_bad_token_keeps_data(tmp_path):
    q = UploadQueue(tmp_path / "q.db")
    worker = FakeWorker()
    q.enqueue(rec(1), [], now=0)
    worker.status = 401
    Uploader(q, worker.client()).step(0)
    assert q.counts() == {"pending": 1, "done": 0, "dead": 0}


def test_duplicate_enqueue_is_ignored(tmp_path):
    q = UploadQueue(tmp_path / "q.db")
    q.enqueue(rec(1), [], now=0)
    q.enqueue(rec(1), [], now=1)
    assert q.counts()["pending"] == 1


def test_no_client_configured_means_queue_only(tmp_path):
    q = UploadQueue(tmp_path / "q.db")
    q.enqueue(rec(1), [], now=0)
    assert Uploader(q, None).step(0) is False
    assert q.counts()["pending"] == 1
