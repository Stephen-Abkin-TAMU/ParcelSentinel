#!/usr/bin/env python3
"""Manage ParcelSentinel temporary PINs.

On the Pi, run as the service user so the database stays owned by it:
    sudo -u sentinel .venv/bin/python tools/pins.py add retrieval --ttl 2d
    sudo -u sentinel .venv/bin/python tools/pins.py add delivery --ttl 12h --label "UPS 1Z..."
    sudo -u sentinel .venv/bin/python tools/pins.py list
    sudo -u sentinel .venv/bin/python tools/pins.py revoke 3
    sudo -u sentinel .venv/bin/python tools/pins.py attempts
The database defaults to /var/lib/parcelsentinel/parcelsentinel.db (or
$PARCELSENTINEL_DB, or ./parcelsentinel.db off the Pi). The new PIN is printed
once and is not stored in readable form.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth import PURPOSES, CredentialStore, default_db_path  # noqa: E402

UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def duration(text: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd]?)", text.strip().lower())
    if not m or float(m.group(1)) <= 0:
        raise argparse.ArgumentTypeError(f"bad duration {text!r} (examples: 90m, 12h, 2d)")
    return float(m.group(1)) * UNITS[m.group(2) or "s"]


def when(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Manage ParcelSentinel PINs")
    ap.add_argument("--db", default=default_db_path(), help="credential database path")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add", help="create a temporary PIN")
    p.add_argument("purpose", choices=PURPOSES,
                   help="delivery or retrieval; both open the box whether or not it holds packages")
    p.add_argument("--ttl", type=duration, default=duration("24h"), help="lifetime (default 24h)")
    p.add_argument("--uses", type=int, default=1, help="successful uses allowed (default 1)")
    p.add_argument("--label", default="", help="note, e.g. carrier or tracking number")
    p.add_argument("--digits", type=int, default=6, help="random PIN length, 4-8 (default 6)")
    p.add_argument("--pin", help="use this PIN instead of a random one (not recommended)")
    p = sub.add_parser("list", help="show credentials")
    p.add_argument("--all", action="store_true", help="include expired, used and revoked")
    p = sub.add_parser("revoke", help="revoke a credential by id")
    p.add_argument("id", type=int)
    p = sub.add_parser("attempts", help="recent PIN attempts (outcomes only)")
    p.add_argument("--limit", type=int, default=20)
    args = ap.parse_args(argv)

    store = CredentialStore(args.db)
    try:
        if args.cmd == "add":
            try:
                pin, cred = store.create(args.purpose, ttl_s=args.ttl, max_uses=args.uses,
                                         label=args.label, pin=args.pin, digits=args.digits)
            except ValueError as e:
                print(f"error: {e}", file=sys.stderr)
                return 2
            print(f"PIN {pin}  (#{cred.id} {cred.purpose}, {cred.max_uses} use(s), "
                  f"expires {when(cred.expires_at)})")
        elif args.cmd == "list":
            now = time.time()
            creds = store.list(include_inactive=args.all)
            if not creds:
                print("no credentials")
            for c in creds:
                status = ("revoked" if c.revoked else "used up" if c.uses >= c.max_uses
                          else "expired" if now >= c.expires_at else "active")
                print(f"#{c.id:<4} {c.purpose:<9} {status:<8} uses {c.uses}/{c.max_uses}  "
                      f"expires {when(c.expires_at)}  {c.label}")
        elif args.cmd == "revoke":
            if not store.revoke(args.id):
                print(f"no active credential #{args.id}", file=sys.stderr)
                return 1
            print(f"revoked #{args.id}")
        elif args.cmd == "attempts":
            until = store.locked_out_until()
            if until:
                print(f"keypad LOCKED OUT until {when(until)}")
            attempts = store.recent_attempts(args.limit)
            if not attempts:
                print("no attempts")
            for a in attempts:
                cid = f"#{a['credential_id']}" if a["credential_id"] else "-"
                print(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(a['ts']))}  "
                      f"{'ACCEPTED' if a['accepted'] else 'rejected':<8} {a['reason']:<11} {cid}")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
