"""Edge service entry point:  python -m edge.main   (SIM=1 for mock hardware)."""

from __future__ import annotations

import logging
import signal
import threading
from concurrent.futures import ThreadPoolExecutor

from edge.access import PinStore, build_keypad
from edge.capture.buffer import SegmentRecorder
from edge.capture.clip import BufferedClipSource
from edge.clock import SystemClock
from edge.config import EdgeConfig, load_config
from edge.hal.camera import CameraTrigger, FileReplaySource, ReolinkHttpApi, ReolinkRtspSource
from edge.hal.gpio import setup_pin_factory
from edge.hal.sensors import GpioSensors
from edge.pipeline import EventFinalizer
from edge.service import EdgeService
from edge.state.store import StateStore
from edge.uplink.client import CloudClient
from edge.uplink.queue import UploadQueue
from edge.uplink.uploader import Uploader
from edge.vision.client import VisionClient
from edge.vision.providers import build_provider

log = logging.getLogger("edge")


def build(cfg: EdgeConfig, clock=None):
    clock = clock or SystemClock()
    setup_pin_factory(cfg.sim)
    data = cfg.data_path
    store = StateStore(data / "state.db")
    queue = UploadQueue(data / "queue.db", cfg.uplink.backoff_min_s, cfg.uplink.backoff_max_s)
    pins = PinStore(data / "pin.hash", cfg.keypad.pin_min_len, cfg.keypad.pin_max_len)

    if cfg.camera.backend == "reolink":
        source = ReolinkRtspSource(cfg.camera)
    else:
        source = FileReplaySource(cfg.resolve(cfg.camera.sim_fixture))
    recorders = [SegmentRecorder(source, data / "segments" / "sub", cfg.capture, "sub")]
    main_clips = None
    if cfg.capture.record_main:
        main_rec = SegmentRecorder(source, data / "segments" / "main", cfg.capture, "main", reencode=False)
        recorders.append(main_rec)
        main_clips = BufferedClipSource(main_rec, cfg.capture, cfg.camera.stream_latency_s)
    clips = BufferedClipSource(recorders[0], cfg.capture, cfg.camera.stream_latency_s)

    trigger = None
    if cfg.camera.backend == "reolink" and cfg.camera.http_api_enabled and cfg.camera.ai_trigger_enabled:
        trigger = CameraTrigger(ReolinkHttpApi(cfg.camera), cfg.camera.ai_poll_s)

    vision = VisionClient(build_provider(cfg.vision), cfg.vision.retries)
    client = None
    if cfg.uplink.base_url and cfg.uplink.device_token.get_secret_value():
        client = CloudClient(cfg.uplink.base_url, cfg.uplink.device_token.get_secret_value(), cfg.uplink.timeout_s)
    else:
        log.warning("API_BASE_URL/DEVICE_TOKEN not set: events are kept in the local queue only")

    finalizer = EventFinalizer(cfg, clock, clips, vision, store, queue, main_clips)
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="finalize")  # one at a time keeps order
    service = EdgeService(cfg, clock, GpioSensors(cfg.gpio), build_keypad(cfg), pins, store, finalizer, executor, trigger)
    return service, Uploader(queue, client), recorders, pins, executor


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    clock = SystemClock()
    service, uploader, recorders, pins, executor = build(cfg, clock)
    log.info("ParcelSentinel edge starting (sim=%s, device=%s)", cfg.sim, cfg.device_id)
    if not pins.is_set():
        log.warning("no resident PIN set: run `python -m edge.tools.set_pin`. Only the delivery key works.")

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    for r in recorders:
        r.start()
    threading.Thread(target=uploader.run, args=(clock, stop), name="uploader", daemon=True).start()
    try:
        while not stop.is_set():
            service.step()
            stop.wait(0.02)
    finally:
        log.info("shutting down")
        for r in recorders:
            r.stop()
        executor.shutdown(wait=True)
        service.close()  # latch pin off and released


if __name__ == "__main__":
    main()
