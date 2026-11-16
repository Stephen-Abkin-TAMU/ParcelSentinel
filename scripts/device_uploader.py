#!/usr/bin/env python3
"""Upload the Pi event journal; does not import the HAL or open a serial port."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import urllib.request
from urllib.parse import urlsplit


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # Never forward the device credential to a redirect target.


def upload_once(database, url, key, *, send=None):
    # mode=rw prevents a mistyped path from creating an empty database.
    with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=rw', uri=True, timeout=0.1)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE IF NOT EXISTS uploaded_events (event_id TEXT PRIMARY KEY)')
        rows = db.execute('''SELECT e.* FROM device_events e
            LEFT JOIN uploaded_events u ON u.event_id=e.event_id
            WHERE u.event_id IS NULL ORDER BY e.rowid LIMIT 50''').fetchall()
        events = [dict(row) for row in rows]
        for event in events:
            event['data'] = json.loads(event['data'])
    payload = json.dumps({'events': events}).encode()
    if send is None:
        req = urllib.request.Request(url, data=payload, headers={
            'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
        with urllib.request.build_opener(NoRedirect).open(req, timeout=20) as response:
            reply = json.loads(response.read(65537))
    else:
        reply = send(payload)
    ids = {e['event_id'] for e in events}
    accepted = reply.get('accepted') if isinstance(reply, dict) else None
    if not isinstance(accepted, list) or any(not isinstance(v, str) for v in accepted) or set(accepted) != ids:
        raise ValueError('Server did not acknowledge the complete batch')
    with closing(sqlite3.connect(database, timeout=0.1)) as db, db:
        db.executemany('INSERT OR IGNORE INTO uploaded_events VALUES (?)', [(v,) for v in accepted])
    return len(events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, help='controller device-events.db path')
    parser.add_argument('--url', required=True, help='website origin, e.g. https://example.workers.dev')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    parsed = urlsplit(args.url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
        parser.error('--url must be an HTTPS origin')
    key = os.environ.get('DEVICE_INGEST_KEY', '')
    if len(key) < 32:
        parser.error('Set DEVICE_INGEST_KEY to the dedicated device secret (at least 32 characters)')
    url = args.url.rstrip('/') + '/api/device/events'
    delay = 5
    while True:
        try:
            count = upload_once(args.database, url, key)
            print(f'Upload acknowledged: {count} events.', flush=True)
            delay = 5
            if args.once: return 0
            time.sleep(1 if count == 50 else 30)
        except (OSError, sqlite3.Error, ValueError) as exc:
            # Never print request headers, key or raw device records.
            print(f'Upload failed ({type(exc).__name__}); saved events will be retried.', file=sys.stderr, flush=True)
            if args.once: return 1
            time.sleep(delay)
            delay = min(delay * 2, 300)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
