"""Hardware bring-up checks (see docs/BRINGUP.md). Each subcommand checks one part.

    python -m edge.tools.hwcheck sensors          live break-beam / reed / PIR readings
    python -m edge.tools.hwcheck keypad           echo key presses (do NOT type the real PIN)
    python -m edge.tools.hwcheck camera           probe RTSP sub/main streams, save one frame each
    python -m edge.tools.hwcheck api              try the optional Reolink HTTP API (snapshot, AI state)
    python -m edge.tools.hwcheck clip --seconds 20  buffer the sub stream, cut a clip, sample frames
    python -m edge.tools.hwcheck vision           send the last hwcheck frames to the real vision model (costs money)
    python -m edge.tools.hwcheck upload           POST /api/health and a test media upload to the Worker
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time

from edge.config import EdgeConfig, load_config


def out_dir(cfg: EdgeConfig):
    d = cfg.data_path / "hwcheck"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cmd_sensors(cfg: EdgeConfig, args) -> int:
    from edge.hal.gpio import setup_pin_factory
    from edge.hal.sensors import GpioSensors

    setup_pin_factory(cfg.sim)
    s = GpioSensors(cfg.gpio)
    print("Ctrl+C to stop. Break the beam, open/close the lid, wave at the PIR.")
    last = None
    try:
        while True:
            r = s.read()
            raw = (s._beam.pin.state, s._reed.pin.state, s._pir.pin.state)
            if (r, raw) != last:
                print(f"{time.strftime('%H:%M:%S')}  package={'PRESENT' if r.package_present else 'absent '}  "
                      f"lid={'closed' if r.lid_closed else 'OPEN  '}  motion={'YES' if r.motion else 'no '}  "
                      f"raw beam/reed/pir={raw}")
                last = (r, raw)
            time.sleep(0.05)
    except KeyboardInterrupt:
        return 0
    finally:
        s.close()


def cmd_keypad(cfg: EdgeConfig, args) -> int:
    from edge.access.keypad import MatrixKeypad
    from edge.hal.gpio import setup_pin_factory

    setup_pin_factory(cfg.sim)
    kp = MatrixKeypad(cfg.gpio.keypad_rows, cfg.gpio.keypad_cols, cfg.keypad.layout, cfg.keypad.scan_settle_s)
    print("Press every key once and compare with the label. Do NOT type the real PIN. Ctrl+C to stop.")
    try:
        while True:
            for k in kp.poll(time.time()):
                print(f"key {k}")
            time.sleep(0.02)
    except KeyboardInterrupt:
        return 0
    finally:
        kp.close()


def _probe(url_args: list[str]) -> dict:
    r = subprocess.run(
        ["ffprobe", "-v", "error", *url_args[:-2], "-select_streams", "v:0",
         "-show_entries", "stream=codec_name,width,height,avg_frame_rate", "-of", "json", url_args[-1]],
        capture_output=True, text=True, timeout=20,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:300])
    return json.loads(r.stdout)["streams"][0]


def cmd_camera(cfg: EdgeConfig, args) -> int:
    from edge.hal.camera import ReolinkRtspSource, redact

    src = ReolinkRtspSource(cfg.camera)
    ok = True
    for stream in ("sub", "main"):
        inp = src.ffmpeg_input(stream)
        print(f"{stream}: {redact(inp[-1], cfg.camera)}")
        try:
            info = _probe(inp)
            print(f"  codec={info.get('codec_name')} size={info.get('width')}x{info.get('height')} fps={info.get('avg_frame_rate')}")
            jpg = out_dir(cfg) / f"{stream}.jpg"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *inp, "-frames:v", "1", str(jpg)], check=True, timeout=30)
            print(f"  saved {jpg}")
        except Exception as exc:
            ok = False
            print(f"  FAILED: {redact(str(exc), cfg.camera)}")
    return 0 if ok else 1


def cmd_api(cfg: EdgeConfig, args) -> int:
    from edge.hal.camera import ReolinkHttpApi

    api = ReolinkHttpApi(cfg.camera)
    for name, fn in (("person_detected", api.person_detected), ("motion_detected", api.motion_detected)):
        try:
            print(f"{name}: {fn()}")
        except Exception as exc:
            print(f"{name}: FAILED ({type(exc).__name__}: {exc})")
    try:
        jpg = out_dir(cfg) / "api_snapshot.jpg"
        jpg.write_bytes(api.snapshot())
        print(f"snapshot saved to {jpg}")
    except Exception as exc:
        print(f"snapshot: FAILED ({type(exc).__name__}: {exc})")
    return 0


def cmd_clip(cfg: EdgeConfig, args) -> int:
    from edge.capture.buffer import SegmentRecorder
    from edge.capture.clip import BufferedClipSource
    from edge.capture.frames import sample_frames
    from edge.hal.camera import FileReplaySource, ReolinkRtspSource

    source = ReolinkRtspSource(cfg.camera) if cfg.camera.backend == "reolink" else FileReplaySource(cfg.resolve(cfg.camera.sim_fixture))
    rec = SegmentRecorder(source, out_dir(cfg) / "segments", cfg.capture)
    rec.start()
    print(f"buffering {args.seconds}s of the sub stream...")
    try:
        time.sleep(args.seconds)
        now = time.time()
        info = BufferedClipSource(rec, cfg.capture, cfg.camera.stream_latency_s).save_clip(now - 6, now - 1, out_dir(cfg) / "clip.mp4")
    finally:
        rec.stop()
    if not info:
        print("FAILED: no clip (check `hwcheck camera` first)")
        return 1
    print(f"clip {info.path} duration={info.duration:.1f}s gaps={len(info.gaps)}")
    frames = sample_frames(info, cfg.frames.count, out_dir(cfg) / "frames", cfg.frames.width, cfg.frames.jpeg_quality)
    print(f"{len(frames)} frames in {out_dir(cfg) / 'frames'}")
    return 0


def cmd_vision(cfg: EdgeConfig, args) -> int:
    from edge.capture.frames import Frame
    from edge.vision.client import VisionClient
    from edge.vision.providers import AnthropicProvider

    paths = sorted((out_dir(cfg) / "frames").glob("frame_*.jpg"))
    if not paths:
        print("no frames: run `hwcheck clip` first")
        return 1
    frames = [Frame(i, float(i), float(i), p) for i, p in enumerate(paths)]
    result = VisionClient(AnthropicProvider(cfg.vision), cfg.vision.retries).analyze(frames, {"before": {}, "after": {}})
    print(json.dumps(result.summary(), indent=2))
    for o in result.observations:
        print(f"  frame {o.frame_index}: {o.label}")
    return 0 if result.available else 1


def cmd_upload(cfg: EdgeConfig, args) -> int:
    import httpx

    base = cfg.uplink.base_url.rstrip("/")
    if not base:
        print("API_BASE_URL is not set")
        return 1
    print("health:", httpx.get(f"{base}/api/health", timeout=10).json())
    token = cfg.uplink.device_token.get_secret_value()
    r = httpx.put(f"{base}/api/device/media/hwcheck-00000000/frame_00.jpg", content=b"\xff\xd8\xff\xd9",
                  headers={"authorization": f"Bearer {token}"}, timeout=10)
    print("test media upload:", r.status_code, r.text[:200])
    return 0 if r.is_success else 1


COMMANDS = {
    "sensors": cmd_sensors, "keypad": cmd_keypad, "camera": cmd_camera, "api": cmd_api,
    "clip": cmd_clip, "vision": cmd_vision, "upload": cmd_upload,
}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=sorted(COMMANDS))
    p.add_argument("--seconds", type=float, default=20.0)
    args = p.parse_args()
    return COMMANDS[args.command](load_config(), args)


if __name__ == "__main__":
    sys.exit(main())
