"""make sim  ->  run all six scenarios end to end and print the classified events.

    python -m edge.sim                       # all scenarios, fake cloud
    python -m edge.sim --scenario pass_by    # one scenario
    python -m edge.sim --upload http://localhost:8787 --token dev-device-token
                                             # also push events + media to a running `npm run dev`
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from edge.sim.runner import T0, ScenarioResult, run_scenario
from edge.sim.scenarios import BY_NAME, SCENARIOS

GREEN, RED, DIM, BOLD, RESET = "\033[32m", "\033[31m", "\033[2m", "\033[1m", "\033[0m"


def print_result(r: ScenarioResult, color: bool) -> None:
    c = (lambda code, s: f"{code}{s}{RESET}") if color else (lambda code, s: s)
    sc = r.scenario
    status = c(GREEN, "PASS") if r.passed else c(RED, "FAIL")
    print(f"\n{c(BOLD, sc.title)}  [{status}]")
    print(f"  expected: {', '.join(sc.expected)}")
    print(f"  got:      {', '.join(r.classes) or '(no events)'}")
    for note in sc.notes:
        print(c(DIM, f"  note: {note}"))
    for line in r.world_log:
        print(c(DIM, f"  world {line}"))
    for n, rec in enumerate(r.records, 1):
        t0 = rec["t_start"]
        print(f"  event {n}: {c(BOLD, rec['event_class'])}  trigger={rec['trigger']}  "
              f"start=+{t0 - T0:.1f}s  length={rec['t_end'] - t0:.1f}s  vision={rec['vision']['status']}  "
              f"media={len(rec['media_keys'])}")
        for e in rec["state_log"]:
            print(c(DIM, f"      +{e['t'] - t0:5.1f}s  {e['kind']:<12} {e['value']}"))
        if rec["observations"]:
            labels = ", ".join(f"{o['label']}@{o['frame_index']}" for o in rec["observations"])
            print(c(DIM, f"      model: {labels}"))
        for line in rec["classification_trace"]:
            print(f"      why: {line}")
    latch = "never released" if not r.latch_high_times else (
        f"released {r.latch_high_times[0]:.1f}s-{r.latch_high_times[-1]:.1f}s")
    print(f"  latch: {latch}")
    print(f"  upload queue: {r.queue_counts}" + (f", fake cloud received {len(r.cloud_events)}" if r.cloud_events else ""))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenario", choices=sorted(BY_NAME), action="append")
    p.add_argument("--upload", metavar="URL", help="Worker base URL to upload to instead of the in-process fake")
    p.add_argument("--token", help="device token for --upload (default: the sim token)")
    p.add_argument("--keep", metavar="DIR", help="keep sim data (clips, frames, SQLite) in DIR")
    p.add_argument("--no-color", action="store_true")
    args = p.parse_args()

    chosen = [BY_NAME[n] for n in args.scenario] if args.scenario else SCENARIOS
    color = sys.stdout.isatty() and not args.no_color
    with tempfile.TemporaryDirectory(prefix="ps-sim-") as tmp:
        workdir = Path(args.keep) if args.keep else Path(tmp)
        results = [run_scenario(sc, workdir, upload_url=args.upload, upload_token=args.token) for sc in chosen]
        for r in results:
            print_result(r, color)
    passed = sum(r.passed for r in results)
    print(f"\n{passed}/{len(results)} scenarios classified as expected")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
