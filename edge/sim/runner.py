"""Runs a scenario through the REAL edge stack (service loop, access control, tracker, capture,
vision client, classifier, upload queue) with sim backends and a fake clock."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from argon2 import PasswordHasher
from gpiozero import Device
from gpiozero.pins.mock import MockFactory

from edge.access import PinStore, SimKeypad
from edge.capture.clip import SimClipSource
from edge.clock import FakeClock
from edge.config import EdgeConfig, load_config
from edge.hal.sensors import GpioSensors, SimSensorRig
from edge.pipeline import EventFinalizer
from edge.service import EdgeService, InlineExecutor
from edge.sim.fake_cloud import FakeWorker, NetworkGate
from edge.sim.fixtures import generate
from edge.sim.scenarios import SIM_PIN, Scenario
from edge.state.store import StateStore
from edge.uplink.client import CloudClient
from edge.uplink.queue import UploadQueue
from edge.uplink.uploader import Uploader
from edge.vision.client import VisionClient
from edge.vision.providers import StubProvider

log = logging.getLogger(__name__)
T0 = 1_760_000_000.0
DT = 0.05
SIM_TOKEN = "sim-device-token"


@dataclass
class ScenarioResult:
    scenario: Scenario
    records: list[dict]
    cloud_events: list[dict]
    latch_high_times: list[float]
    uploaded_before_reconnect: int = 0
    world_log: list[str] = field(default_factory=list)
    queue_counts: dict = field(default_factory=dict)

    @property
    def classes(self) -> list[str]:
        return [r["event_class"] for r in self.records]

    @property
    def passed(self) -> bool:
        return self.classes == self.scenario.expected


def sim_config(base: EdgeConfig, workdir: Path, sc: Scenario) -> EdgeConfig:
    data = base.model_dump()
    data["sim"] = True
    data["data_dir"] = str(workdir / sc.name)
    data["camera"]["backend"] = "sim"
    data["vision"]["provider"] = "stub"
    return EdgeConfig.model_validate(data)


def run_scenario(sc: Scenario, workdir: Path, base: EdgeConfig | None = None, upload_url: str | None = None,
                 upload_token: str | None = None) -> ScenarioResult:
    cfg = sim_config(base or load_config(env={"SIM": "1"}), workdir, sc)
    old_factory = Device.pin_factory
    Device.pin_factory = MockFactory()
    clock = FakeClock(T0)
    net = {"up": sc.network_initially}
    world: list[str] = []
    try:
        data = cfg.data_path
        pins = PinStore(data / "pin.hash", hasher=PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
        pins.set_pin(SIM_PIN)

        sensors = GpioSensors(cfg.gpio)
        rig = SimSensorRig(cfg.gpio)
        rig.set_package(sc.package_initially)
        rig.set_lid(True)
        rig.set_motion(False)
        keypad = SimKeypad()

        store = StateStore(data / "state.db")
        queue = UploadQueue(data / "queue.db", cfg.uplink.backoff_min_s, cfg.uplink.backoff_max_s)
        fake = FakeWorker(SIM_TOKEN)
        if upload_url:
            inner = httpx.HTTPTransport()
            client = CloudClient(upload_url, upload_token or SIM_TOKEN, transport=NetworkGate(inner, net))
        else:
            client = CloudClient("https://worker.sim", SIM_TOKEN, transport=NetworkGate(fake.transport(), net))
        uploader = Uploader(queue, client)

        fixture = generate(sc.fixture)
        vision = VisionClient(StubProvider(sc.vision_actions, online=lambda: net["up"]), cfg.vision.retries)
        finalizer = EventFinalizer(cfg, clock, SimClipSource(fixture, cfg.capture), vision, store, queue)
        service = EdgeService(cfg, clock, sensors, keypad, pins, store, finalizer, InlineExecutor())
        latch_pin = Device.pin_factory.pin(cfg.gpio.latch)

        steps = sorted(sc.steps, key=lambda s: s[0])
        latch_high: list[float] = []
        uploaded_before_reconnect = 0
        i = 0
        t = 0.0
        while t <= sc.duration_s:
            while i < len(steps) and steps[i][0] <= t + 1e-9:
                _, action, arg = steps[i]
                i += 1
                if action == "motion":
                    rig.set_motion(bool(arg))
                elif action == "package":
                    rig.set_package(bool(arg))
                elif action == "lid_open":
                    if latch_pin.state:
                        rig.set_lid(False)
                    else:
                        world.append(f"+{t:.1f}s lid pulled but held shut by the latch")
                elif action == "force_lid":
                    rig.set_lid(False)
                    world.append(f"+{t:.1f}s lid forced open")
                elif action == "lid_close":
                    rig.set_lid(True)
                elif action == "keys":
                    keypad.press(str(arg))
                elif action == "network":
                    if arg and not net["up"]:
                        uploaded_before_reconnect = len(fake.events)
                    net["up"] = bool(arg)
                    world.append(f"+{t:.1f}s network {'up' if arg else 'down'}")
            service.step()
            uploader.step(clock.now())
            if latch_pin.state:
                latch_high.append(t)
            clock.advance(DT)
            t = round(t + DT, 6)
            if t > sc.steps[-1][0] + 60 and queue.head() is None and service.tracker.active is None:
                break
        service.close()
        result = ScenarioResult(sc, list(finalizer.records), list(fake.events), latch_high,
                                uploaded_before_reconnect, world, queue.counts())
        store.close()
        queue.close()
        return result
    finally:
        Device.pin_factory.reset()
        Device.pin_factory = old_factory
