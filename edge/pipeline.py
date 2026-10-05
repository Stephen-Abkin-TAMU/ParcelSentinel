"""Event finalization: clip -> frames -> vision -> classify -> event record -> local log + upload queue.

Runs off the main loop (a worker thread on the Pi) so keypad and latch handling never wait on
ffmpeg or the network. Every step degrades gracefully: no clip means no frames, no frames or no
network means vision is skipped/unavailable, and the classifier then uses sensors and keypad only.
"""

from __future__ import annotations

import logging
from pathlib import Path

from edge.capture.clip import ClipInfo, ClipSource
from edge.capture.frames import Frame, sample_frames
from edge.clock import Clock
from edge.config import EdgeConfig
from edge.state.classifier import classify
from edge.state.model import TrackedEvent
from edge.state.store import StateStore
from edge.uplink.queue import UploadQueue
from edge.uplink.record import validate_record
from edge.vision.client import VisionClient

log = logging.getLogger(__name__)


class EventFinalizer:
    def __init__(
        self,
        cfg: EdgeConfig,
        clock: Clock,
        clip_source: ClipSource | None,
        vision: VisionClient,
        store: StateStore,
        queue: UploadQueue,
        main_clip_source: ClipSource | None = None,
    ) -> None:
        self.cfg = cfg
        self.clock = clock
        self.clip_source = clip_source
        self.main_clip_source = main_clip_source
        self.vision = vision
        self.store = store
        self.queue = queue
        self.records: list[dict] = []

    def _clip(self, source: ClipSource | None, ev: TrackedEvent, out: Path) -> ClipInfo | None:
        if source is None:
            return None
        try:
            return source.save_clip(ev.t_start, ev.t_end or ev.t_start, out)
        except Exception as exc:
            log.warning("event %s: clip capture failed: %s", ev.event_id, exc)
            return None

    def finalize(self, ev: TrackedEvent) -> dict:
        ev_dir = self.cfg.data_path / "events" / ev.event_id
        clip = self._clip(self.clip_source, ev, ev_dir / "clip.mp4")
        frames: list[Frame] = []
        if clip:
            try:
                frames = sample_frames(clip, self.cfg.frames.count, ev_dir, self.cfg.frames.width, self.cfg.frames.jpeg_quality)
            except Exception as exc:
                log.warning("event %s: frame sampling failed: %s", ev.event_id, exc)
        main_clip = self._clip(self.main_clip_source, ev, ev_dir / "clip_main.mp4") if self.cfg.capture.record_main else None

        final = ev.final or ev.initial
        context = {"before": ev.initial.to_dict(), "after": final.to_dict()}
        vision = self.vision.analyze(frames, context)
        result = classify(ev.initial, ev.entries, vision.observations, vision.available)

        trace = list(result.trace)
        if clip is None:
            trace.append("camera clip unavailable for this event")
        elif clip.gaps:
            trace.append(f"camera stream had {len(clip.gaps)} gap(s) during this event")
        if ev.ended_by == "max_duration":
            trace.append(f"event closed at the {self.cfg.event.max_event_s:.0f}s maximum length")

        media: list[tuple[str, str]] = []
        if clip:
            media.append(("clip.mp4", str(clip.path)))
        if main_clip:
            media.append(("clip_main.mp4", str(main_clip.path)))
        media += [(f.path.name, str(f.path)) for f in frames]

        record = {
            "schema_version": 1,
            "event_id": ev.event_id,
            "device_id": self.cfg.device_id,
            "t_start": ev.t_start,
            "t_end": ev.t_end or ev.t_start,
            "trigger": ev.trigger,
            "ended_by": ev.ended_by,
            "initial_state": ev.initial.to_dict(),
            "final_state": final.to_dict(),
            "state_log": [e.to_dict() for e in ev.entries],
            "observations": [o.to_dict() for o in vision.observations],
            "vision": vision.summary(),
            "event_class": result.event_class,
            "classification_trace": [line[:500] for line in trace[:100]],
            "media_keys": [f"events/{ev.event_id}/{name}" for name, _ in media],
        }
        validate_record(record)
        self.store.save_event(record)
        self.queue.enqueue(record, media, self.clock.now())
        self.records.append(record)
        log.info("event %s classified %s (vision %s)", ev.event_id, result.event_class, vision.status)
        return record
