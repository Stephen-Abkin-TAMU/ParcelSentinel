#!/usr/bin/env python3
"""Simple local lock/unlock check for a Pi connected to the ESP32."""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hal import HardwareConfig, create_hal  # noqa: E402


def positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("seconds must be a positive number") from exc
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("seconds must be a finite positive number")
    return seconds


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Control the local ParcelSentinel latch")
    parser.add_argument("--mock", action="store_true", help="simulate hardware on this computer")
    parser.add_argument("--port", help="ESP32 serial port, e.g. /dev/ttyUSB0 or COM3")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("lock", help="engage the latch now")
    unlock = sub.add_parser("unlock", help="release briefly, then relock")
    unlock.add_argument("--seconds", type=positive_seconds, default=5.0,
                        help="release duration, capped by the HAL and ESP32 (default: 5)")
    args = parser.parse_args(argv)

    try:
        config = HardwareConfig()
        if args.port:
            # The real backend gives the environment override precedence.
            import os
            os.environ["PARCELSENTINEL_SERIAL"] = args.port
        if args.mock:
            print("SIMULATION: no physical lock is connected.")
        with create_hal("mock" if args.mock else "real", config=config) as hal:
            if hasattr(hal, "wait_for_link") and not hal.wait_for_link(timeout=5.0):
                raise RuntimeError("no state received from ESP32")
            # A state report only proves ESP32 -> Pi communication. After a
            # reset the first heartbeat may have arrived before firmware boot.
            # An acknowledged PING establishes the link before UNLOCK.
            hal.ping()
            if args.action == "lock":
                if not hal.lock():
                    raise RuntimeError("ESP32 did not confirm lock")
                print("Latch locked.")
                return 0

            granted = hal.unlock(args.seconds, reason="LOCAL_HARDWARE_TEST")
            if not granted:
                raise RuntimeError("ESP32 did not confirm unlock")
            print(f"Latch unlocked for up to {granted:g} seconds.")
            time.sleep(granted)
            if not hal.lock():
                raise RuntimeError("ESP32 did not confirm relock")
            print("Latch locked.")
            return 0
    except (OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except ModuleNotFoundError as exc:
        if exc.name != "serial":
            raise
        print("error: install the serial driver with: python -m pip install pyserial", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted; closing the HAL locks the latch.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
