import subprocess
import time
from pathlib import Path

import pytest

from edge.capture import ffmpeg
from edge.capture.buffer import SegmentRecorder, list_segments
from edge.capture.clip import BufferedClipSource, ClipInfo, SimClipSource, assemble_from_segments, clip_window
from edge.capture.frames import sample_frames, sample_times
from edge.config import CaptureConfig
from edge.hal.camera import FileReplaySource
from edge.sim.fixtures import FIXTURES, generate

pytestmark = pytest.mark.skipif(not ffmpeg.have_ffmpeg(), reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def scene() -> Path:
    return generate("scene")


def test_sample_times_are_even_and_inside_clip():
    assert sample_times(8.0, 4) == [1.0, 3.0, 5.0, 7.0]
    assert sample_times(0, 4) == []


def test_clip_window_keeps_preroll_and_caps_length():
    cfg = CaptureConfig(preroll_s=5, max_clip_s=30)
    assert clip_window(100, 110, cfg) == (95, 110)
    assert clip_window(100, 200, cfg) == (95, 125)


def test_sample_frames_from_fixture(scene, tmp_path):
    clip = ClipInfo(scene, t0=1000.0, duration=ffmpeg.probe_duration(scene))
    frames = sample_frames(clip, 6, tmp_path, width=160)
    assert len(frames) == 6
    assert [f.index for f in frames] == list(range(6))
    assert all(b.t > a.t for a, b in zip(frames, frames[1:], strict=False))
    assert frames[0].t == pytest.approx(1000.0 + 1.0)
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width", "-of", "csv=p=0", str(frames[0].path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert out == "160"


def test_assemble_from_named_segments(scene, tmp_path):
    seg_dir = tmp_path / "segs"
    seg_dir.mkdir()
    # Cut the fixture into 2 s segments, then name them as if recorded at wall clock 5000 + 2k.
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(scene), "-c", "copy", "-f", "segment", "-segment_time", "2",
         "-reset_timestamps", "1", str(seg_dir / "raw_%02d.ts")],
        check=True,
    )
    raws = sorted(seg_dir.glob("raw_*.ts"))
    for k, p in enumerate(raws):
        p.rename(seg_dir / f"seg_{5000 + 2 * k}.ts")
    assert len(list_segments(seg_dir)) == len(raws)
    info = assemble_from_segments(seg_dir, 5003.0, 5007.0, tmp_path / "clip.mp4")
    assert info is not None
    assert info.t0 == 5002.0                  # starts at the segment containing t0
    assert 5.5 <= info.duration <= 6.5        # segments 5002, 5004, 5006


def test_sim_clip_source(scene, tmp_path):
    src = SimClipSource(scene, CaptureConfig(preroll_s=2, max_clip_s=30))
    info = src.save_clip(100.0, 104.0, tmp_path / "clip.mp4")
    assert info is not None and info.t0 == 98.0
    assert 5.0 <= info.duration <= 7.0


@pytest.mark.slow
def test_segment_recorder_live_replay_reconnect(scene, tmp_path):
    """Real-time: replay the fixture as a live stream, buffer it, drop the stream, reconnect."""
    cfg = CaptureConfig(segment_s=1.0, preroll_s=1.0, max_clip_s=10, reconnect_min_s=0.5, stall_timeout_s=5)
    rec = SegmentRecorder(FileReplaySource(scene), tmp_path / "segs", cfg)
    rec.start()
    try:
        deadline = time.time() + 15
        while len(list_segments(rec.dir)) < 4 and time.time() < deadline:
            time.sleep(0.2)
        assert len(list_segments(rec.dir)) >= 4, "recorder produced no segments"
        rec.kill_ffmpeg()
        time.sleep(1.5)
        deadline = time.time() + 10
        while not rec.gaps and time.time() < deadline:
            time.sleep(0.2)
        assert rec.gaps, "reconnect gap was not recorded"
        now = time.time()
        info = BufferedClipSource(rec, cfg).save_clip(now - 3, now - 1, tmp_path / "clip.mp4")
        assert info is not None and info.duration > 0.5
    finally:
        rec.stop()


def test_fixtures_exist_for_all_scenarios():
    for name in ("scene", "delivery", "retrieval", "passby", "tamper"):
        assert (FIXTURES / f"{name}.mp4").exists()
