"""Generate small synthetic video clips for tests and the sim camera:  python -m edge.sim.fixtures

Each clip is a plain background with a moving box (a stand-in for a person / package), H.264,
low resolution, so the files stay small enough to commit.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

from edge.config import REPO_ROOT

FIXTURES = REPO_ROOT / "tests" / "fixtures"

# name -> (background colour, box colour, box path expression)
CLIPS = {
    "scene": ("0x404850", "orange", "mod(t*40,280)"),
    "delivery": ("0x3a4a3a", "0xC08040", "min(t*30,200)"),
    "retrieval": ("0x3a3a4a", "0x4080C0", "max(200-t*30,20)"),
    "passby": ("0x4a4a4a", "white", "mod(t*60,300)"),
    "tamper": ("0x4a3a3a", "red", "140+20*sin(t*6)"),
}


def generate(name: str, out_dir: Path = FIXTURES, seconds: int = 12, force: bool = False) -> Path:
    out = out_dir / f"{name}.mp4"
    if out.exists() and not force:
        return out
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg not found on PATH")
    bg, box, x = CLIPS[name]
    out_dir.mkdir(parents=True, exist_ok=True)
    vf = f"drawbox=x='{x}':y=60:w=40:h=60:color={box}:t=fill"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=c={bg}:s=320x180:r=15:d={seconds}",
            "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "32",
            "-g", "15", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out),
        ],
        check=True,
    )
    return out


def ensure_all(force: bool = False) -> list[Path]:
    return [generate(n, force=force) for n in CLIPS]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--force", action="store_true", help="regenerate even if the files exist")
    args = p.parse_args()
    for path in ensure_all(args.force):
        print(f"{path.relative_to(REPO_ROOT)}  {path.stat().st_size // 1024} KiB")


if __name__ == "__main__":
    main()
