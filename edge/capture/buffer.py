"""Rolling buffer of the camera SUB stream as short MPEG-TS segments named by wall-clock start time.

One ffmpeg process per stream writes  <dir>/seg_<epoch>.ts  via the segment muxer. A supervisor
thread restarts ffmpeg with exponential backoff when the RTSP stream drops or stalls, and records
each outage as a gap so clips can report missing video. Old segments are deleted after retention_s.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from edge.config import CaptureConfig
from edge.hal.camera import StreamSource

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Segment:
    start: float
    path: Path


@dataclass(frozen=True)
class Gap:
    start: float
    end: float


def list_segments(directory: Path) -> list[Segment]:
    segs = []
    for p in directory.glob("seg_*.ts"):
        try:
            segs.append(Segment(float(p.stem.split("_", 1)[1]), p))
        except ValueError:
            continue
    return sorted(segs, key=lambda s: s.start)


class SegmentRecorder:
    def __init__(
        self,
        source: StreamSource,
        directory: Path,
        cfg: CaptureConfig,
        stream: str = "sub",
        reencode: bool | None = None,
    ) -> None:
        self.source = source
        self.dir = directory
        self.cfg = cfg
        self.stream = stream
        self.reencode = cfg.reencode_sub if reencode is None else reencode
        self.gaps: list[Gap] = []
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def ffmpeg_args(self) -> list[str]:
        seg = self.cfg.segment_s
        if self.reencode:
            codec = [
                "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                "-force_key_frames", f"expr:gte(t,n_forced*{seg})",
            ]
        else:
            codec = ["-c:v", "copy"]
        return [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
            *self.source.ffmpeg_input(self.stream),
            "-map", "0:v:0", "-an", *codec,
            "-f", "segment", "-segment_time", str(seg), "-segment_format", "mpegts",
            "-reset_timestamps", "1", "-strftime", "1", str(self.dir / "seg_%s.ts"),
        ]

    def start(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self._stop.clear()
        self._thread = threading.Thread(target=self._supervise, name=f"recorder-{self.stream}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._kill()
        if self._thread:
            self._thread.join(timeout=5)

    def kill_ffmpeg(self) -> None:
        """Test hook: simulate an RTSP drop."""
        self._kill()

    def _kill(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.kill()

    def _supervise(self) -> None:
        backoff = self.cfg.reconnect_min_s
        down_since: float | None = None
        while not self._stop.is_set():
            started = time.time()
            with self._lock, open(self.dir / f"ffmpeg-{self.stream}.log", "w") as errlog:
                self._proc = subprocess.Popen(
                    self.ffmpeg_args(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errlog
                )
            log.info("recorder %s connected to %s", self.stream, self.source.describe())
            if down_since is not None:
                self.gaps.append(Gap(down_since, started))
                log.warning("recorder %s gap %.1fs", self.stream, started - down_since)
                down_since = None
            self._watch(self._proc)
            if self._stop.is_set():
                break
            down_since = time.time()
            if down_since - started > 30:
                backoff = self.cfg.reconnect_min_s  # it ran fine for a while: reset the backoff
            log.warning("recorder %s exited (rc=%s), reconnecting in %.1fs", self.stream, self._proc.returncode, backoff)
            self._stop.wait(backoff)
            backoff = min(backoff * 2, self.cfg.reconnect_max_s)

    def _watch(self, proc: subprocess.Popen) -> None:
        while proc.poll() is None and not self._stop.is_set():
            self._stop.wait(0.5)
            self._prune()
            newest = self.newest_segment_time()
            ref = max(newest or 0.0, self._started_at(proc))
            if time.time() - ref > self.cfg.stall_timeout_s:
                log.warning("recorder %s stalled, restarting ffmpeg", self.stream)
                proc.kill()
        proc.wait()

    def _started_at(self, proc: subprocess.Popen) -> float:
        if not hasattr(proc, "_ps_started"):
            proc._ps_started = time.time()  # type: ignore[attr-defined]
        return proc._ps_started  # type: ignore[attr-defined]

    def _prune(self) -> None:
        cutoff = time.time() - self.cfg.buffer_retention_s
        for seg in list_segments(self.dir)[:-1]:
            if seg.start < cutoff:
                seg.path.unlink(missing_ok=True)
        self.gaps = [g for g in self.gaps if g.end >= cutoff]

    def newest_segment_time(self) -> float | None:
        segs = list_segments(self.dir)
        return segs[-1].path.stat().st_mtime if segs else None

    def wait_until_flushed(self, t: float, timeout: float) -> bool:
        """Block until a segment that STARTS after t exists, so the one covering t is complete."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            segs = list_segments(self.dir)
            if segs and segs[-1].start > t:
                return True
            time.sleep(0.2)
        return False

    def gaps_between(self, t0: float, t1: float) -> list[Gap]:
        return [g for g in self.gaps if g.end > t0 and g.start < t1]
