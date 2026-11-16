#!/usr/bin/env python3
"""Read recent local device events without opening the ESP32 serial port."""
import argparse
import json
import sqlite3
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", help="path to device-events.db")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    try:
        with sqlite3.connect(Path(args.database).resolve().as_uri() + "?mode=ro", uri=True) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT * FROM device_events ORDER BY rowid DESC LIMIT ?", (args.limit,))
            for row in rows:
                event = dict(row)
                event["data"] = json.loads(event["data"])
                print(json.dumps(event))
    except sqlite3.Error as exc:
        parser.exit(1, f"Cannot read event journal: {exc}\n")


if __name__ == "__main__":
    main()
