"""Set the resident PIN on the Pi:  python -m edge.tools.set_pin

Prompts twice without echo and stores only the argon2 hash (data_dir/pin.hash).
"""

from __future__ import annotations

import getpass
import sys

from edge.access.pin import PinStore
from edge.config import load_config


def main() -> int:
    cfg = load_config()
    store = PinStore(cfg.data_path / "pin.hash", cfg.keypad.pin_min_len, cfg.keypad.pin_max_len)
    pin = getpass.getpass(f"New PIN ({cfg.keypad.pin_min_len}-{cfg.keypad.pin_max_len} digits): ")
    if getpass.getpass("Repeat PIN: ") != pin:
        print("PINs do not match", file=sys.stderr)
        return 1
    try:
        store.set_pin(pin)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"PIN hash saved to {store.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
