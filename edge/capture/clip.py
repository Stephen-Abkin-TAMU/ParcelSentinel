"""Assemble one clip from buffered segments, and clip sources (real buffer or sim fixture replay)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from edge.capture import ffmpeg
from edge.capture.buffer import Gap, SegmentRecorder, list_segments
from edge.config import CaptureConfig


@dataclass
class ClipInfo:
    path: Path
    t0: float           # wall-clock time of the first frame in the clip
    duration: float
    gaps: list[Gap] = field(default_factory=list)


class ClipSource(Protocol):
    def save_clip(self, t_start: float, t_end: float, out: Path) -> ClipInfo | None: ...


def clip_window(t_start: float, t_end: float, cfg: CaptureConfig) -> tuple[float, float]:
    """Pre-roll before the trigger, capped at max_clip_s (the start of the event is kept)."""
    t0 = t_start - cfg.preroll_s
    return t0, min(t_end, t0 + cfg.max_clip_s)


def assemble_from_segments(seg_dir: Path, t0: float, t1: float, out: Path, latency_s: float = 0.0) -> ClipInfo | None:
    segs = list_segments(seg_dir)
    if len(segs) < 2:
        return None
    complete = segs[:-1]  # the newest segment is still being written
    chosen = []
    for i, s in enumerate(complete):
        end = segs[i + 1].start
        if end > t0 and s.start < t1:
            chosen.append(s)
    if not chosen:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    listing = out.with_suffix(".txt")
    listing.write_text("".join(f"file '{s.path.resolve()}'\n" for s in chosen))
    ffmpeg.run(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(out)])
    listing.unlink(missing_ok=True)
    return ClipInfo(out, chosen[0].start - latency_s, ffmpeg.probe_duration(out))


class BufferedClipSource:
    def __init__(self, recorder: SegmentRecorder, cfg: CaptureConfig, latency_s: float = 0.0) -> None:
        self.recorder = recorder
        self.cfg = cfg
        self.latency_s = latency_s

    def save_clip(self, t_start: float, t_end: float, out: Path) -> ClipInfo | None:
        t0, t1 = clip_window(t_start, t_end, self.cfg)
        self.recorder.wait_until_flushed(t1 + self.latency_s, timeout=2 * self.cfg.segment_s + 3)
        info = assemble_from_segments(self.recorder.dir, t0 + self.latency_s, t1 + self.latency_s, out, self.latency_s)
        if info:
            info.gaps = self.recorder.gaps_between(t0, t1)
        return info


class SimClipSource:
    """Sim camera for fake-time runs: the clip is the fixture file trimmed to the event length."""

    def __init__(self, fixture: Path, cfg: CaptureConfig) -> None:
        self.fixture = fixture
        self.cfg = cfg

    def save_clip(self, t_start: float, t_end: float, out: Path) -> ClipInfo | None:
        if not self.fixture.exists():
            return None
        t0, t1 = clip_window(t_start, t_end, self.cfg)
        length = min(max(t1 - t0, 1.0), ffmpeg.probe_duration(self.fixture))
        out.parent.mkdir(parents=True, exist_ok=True)
        if ffmpeg.have_ffmpeg():
            ffmpeg.run(["-i", str(self.fixture), "-t", f"{length:.2f}", "-c", "copy", "-movflags", "+faststart", str(out)])
        else:
            shutil.copyfile(self.fixture, out)
        return ClipInfo(out, t0, ffmpeg.probe_duration(out) if ffmpeg.have_ffmpeg() else length)
