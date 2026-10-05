"""Latch bench test for hardware bring-up:  python -m edge.access.bench --pulse 1

Lives inside edge.access because nothing else may touch the latch driver. Pulses the solenoid once
for the given time (capped by config) after an explicit confirmation. Run with the lid OPEN and
hands clear of the strike.
"""

from __future__ import annotations

import argparse
import time

from edge.access._latch import GpioLatch
from edge.config import load_config
from edge.hal.gpio import setup_pin_factory


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pulse", type=float, default=1.0, help="seconds to energize (capped at latch.max_pulse_s)")
    p.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    args = p.parse_args()

    cfg = load_config()
    setup_pin_factory(cfg.sim)
    if not args.yes and input(f"Energize latch on GPIO{cfg.gpio.latch} for {args.pulse:.1f}s? Type 'yes': ") != "yes":
        print("aborted")
        return 1
    latch = GpioLatch(cfg.gpio.latch, cfg.gpio.latch_active_high, cfg.latch.max_pulse_s, hw_timer=False)
    try:
        start = time.time()
        duration = latch.pulse(args.pulse, start)
        print(f"latch ON (slug should retract) for {duration:.1f}s")
        while not latch.update(time.time()):
            time.sleep(0.01)
        print(f"latch OFF after {time.time() - start:.2f}s (slug should extend)")
    finally:
        latch.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
