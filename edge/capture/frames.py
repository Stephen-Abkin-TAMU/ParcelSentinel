"""Extract N evenly spaced, timestamped, downscaled JPEG frames from a clip."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from edge.capture import ffmpeg
from edge.capture.clip import ClipInfo


@dataclass(frozen=True)
class Frame:
    index: int
    t: float          # wall-clock time of the frame
    offset_s: float   # seconds from the start of the clip
    path: Path


def sample_times(duration: float, n: int) -> list[float]:
    """Centres of n equal slices, so the first/last frames are not the clip edges."""
    if duration <= 0 or n <= 0:
        return []
    return [(i + 0.5) * duration / n for i in range(n)]


def sample_frames(clip: ClipInfo, n: int, out_dir: Path, width: int = 640, quality: int = 4) -> list[Frame]:
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for i, off in enumerate(sample_times(clip.duration, n)):
        path = out_dir / f"frame_{i:02d}.jpg"
        ffmpeg.run([
            "-ss", f"{off:.3f}", "-i", str(clip.path), "-frames:v", "1",
            "-vf", f"scale='min({width},iw)':-2", "-q:v", str(quality), str(path),
        ])
        if path.exists() and path.stat().st_size > 0:
            frames.append(Frame(len(frames), clip.t0 + off, off, path))
    return frames
