#!/usr/bin/env python3
"""Read-only Gmail → ParcelSentinel camera bridge. No mailbox writes."""
import argparse
import email
import getpass
import hashlib
import imaplib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from email import policy
from email.utils import parseaddr
from urllib.error import HTTPError
from urllib.parse import urlparse
from urllib.request import Request, HTTPRedirectHandler, build_opener
from zoneinfo import ZoneInfo

VIDEO_LIMIT = 8 * 1024 * 1024
RAW_LIMIT = 12 * 1024 * 1024
IMAGE_LIMIT = 1024 * 1024
SUBJECT = re.compile(r'^Person Detected from (.{1,80}) at (\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})$')


class StorageFull(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward a bridge credential to another destination.


def keychain_secret(service, account):
    if sys.platform != 'darwin':
        raise ValueError('--use-keychain requires macOS')
    result = subprocess.run(['/usr/bin/security', 'find-generic-password', '-s', service, '-a', account, '-w'], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f'The {service} credential is not available in Keychain.')
    return result.stdout.rstrip('\n')


def sample_video(video, rotation=0):
    """Decode once; label actual frame times, with <=6 frames, all <=30 seconds."""
    import av
    from PIL import Image, ImageDraw
    if not 12 <= len(video) <= VIDEO_LIMIT or video[4:8] != b'ftyp':
        raise ValueError('Expected an MP4 of at most 8 MiB')
    with av.open(io.BytesIO(video)) as container:
        if not container.streams.video:
            raise ValueError('No video stream found')
        stream = container.streams.video[0]
        if stream.width * stream.height > 4096 * 2160:
            raise ValueError('Pilot decoding is limited to 4K frames')
        stream.codec_context.thread_count = 2
        duration = float(stream.duration * stream.time_base) if stream.duration is not None else (container.duration or 0) / av.time_base
        if not 0 < duration <= 300:
            raise ValueError('Video must be between 0 and 300 seconds')
        # Stay just inside the interval so a frame past 30s is never substituted.
        end = min(29.8, max(0, duration - 0.2))
        targets = [end * i / 5 for i in range(6)]
        samples, stamps, target_index = [], [], 0
        origin = float((stream.start_time or 0) * stream.time_base)
        for decoded_count, frame in enumerate(container.decode(stream)):
            if decoded_count >= 2400:
                break
            if frame.time is None:
                continue
            stamp = float(frame.time) - origin
            if stamp > min(30, duration) or len(samples) >= 6:
                break
            if stamp < 0 or stamp + 0.0001 < targets[target_index]:
                continue
            rounded = round(stamp, 3)
            if stamps and rounded <= stamps[-1]:
                continue
            image = frame.to_image().convert('RGB')
            if rotation:
                image = image.rotate(-rotation, expand=True)
            image.thumbnail((480, 300))
            samples.append(image)
            stamps.append(rounded)
            target_index += 1
        if not samples:
            raise ValueError('No usable frames found in the first 30 seconds')
        sheet = Image.new('RGB', (480 * 3, 332 * ((len(samples) + 2) // 3)), '#152a24')
        draw = ImageDraw.Draw(sheet)
        for index, (image, stamp) in enumerate(zip(samples, stamps)):
            x, y = index % 3 * 480, index // 3 * 332
            sheet.paste(image, (x + (480 - image.width) // 2, y + (300 - image.height) // 2))
            draw.text((x + 12, y + 309), f'Frame {index + 1} | {stamp:g}s', fill='white')
        output = io.BytesIO()
        sheet.save(output, 'JPEG', quality=85)
        if output.tell() > IMAGE_LIMIT:
            raise ValueError('Contact sheet exceeds 1 MiB')
        return round(duration, 3), stamps, output.getvalue()


def parse_camera_email(raw, sender, timezone):
    if len(raw) > RAW_LIMIT:
        raise ValueError('Email exceeds size limit')
    message = email.message_from_bytes(raw, policy=policy.default)
    if parseaddr(str(message.get('From', '')))[1].lower() != sender.lower():
        raise ValueError('Unexpected sender')
    match = SUBJECT.fullmatch(str(message.get('Subject', '')))
    if not match:
        raise ValueError('Not a camera Person Detected alert')
    timestamp = datetime.strptime(match[2], '%Y/%m/%d %H:%M:%S').replace(tzinfo=ZoneInfo(timezone)).isoformat()
    candidates = [part for part in message.iter_attachments() if str(part.get_filename() or '').lower().endswith('.mp4')]
    if len(candidates) != 1:
        raise ValueError('Expected exactly one MP4 attachment')
    video = candidates[0].get_payload(decode=True)
    if not video or len(video) > VIDEO_LIMIT:
        raise ValueError('Attachment is missing or exceeds 8 MiB')
    return {'camera': match[1], 'timestamp': timestamp, 'detection': 'Person Detected'}, video


def request_json(base, key, path, body=None, content_type=None, *, background_report=False):
    headers = {'Authorization': f'Bearer {key}', 'User-Agent': 'ParcelSentinel/1.0'}
    if content_type:
        headers['Content-Type'] = content_type
    if background_report:
        headers['Prefer'] = 'respond-async'
    request = Request(base + '/api/live/' + path, data=body, headers=headers)
    try:
        with build_opener(NoRedirect).open(request, timeout=180) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 507:
            raise StorageFull('Website storage is full. Waiting for you to delete clips; no existing clips were removed.') from None
        # Never print raw provider responses, which could include credentials.
        raise RuntimeError(f'Workspace returned HTTP {error.code}; check its configuration.') from None


def multipart(metadata, video, frames):
    boundary = 'ParcelSentinel' + os.urandom(16).hex()
    parts = []
    for name, filename, kind, content in [('metadata', None, 'application/json', json.dumps(metadata).encode()), ('video', 'event.mp4', 'video/mp4', video), ('frames', 'frames.jpg', 'image/jpeg', frames)]:
        disposition = f'Content-Disposition: form-data; name="{name}"' + (f'; filename="{filename}"' if filename else '')
        parts.append(f'--{boundary}\r\n{disposition}\r\nContent-Type: {kind}\r\n\r\n'.encode() + content + b'\r\n')
    return b''.join(parts) + f'--{boundary}--\r\n'.encode(), f'multipart/form-data; boundary={boundary}'


def process(metadata, video, args, key):
    duration, times, frames = sample_video(video, args.rotation)
    metadata.update(durationSeconds=duration, frameSeconds=times, rotationDegrees=args.rotation)
    if args.dry_run:
        output = Path(args.output)
        output.mkdir(parents=True, exist_ok=True, mode=0o700)
        (output / 'frames.jpg').write_bytes(frames)
        (output / 'metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
        print(f'Prepared {len(times)} frames from a {duration:g}s original. No upload or AI call made. Files: {output.resolve()}')
        return {'id': hashlib.sha256(video).hexdigest(), 'reportStatus': 'dry_run'}
    body, content_type = multipart(metadata, video, frames)
    options = {'background_report': True} if getattr(args, 'watch', False) else {}
    result = request_json(args.url, key, 'reports/reanalyze' if getattr(args, 'reanalyze_existing', False) else 'ingest', body, content_type, **options)
    if result.get('reportStatus') == 'queued' and options:
        args.report_wake.set()
    age = max(0, (datetime.now().astimezone() - datetime.fromisoformat(metadata['timestamp'])).total_seconds())
    status = 'already handled' if result.get('duplicate') else result.get('reportStatus', 'saved')
    print(f'Event {result["id"][:12]}: {status} ({age:.1f}s since camera event)', flush=True)
    return result


def run_reports(url, key, wake, stop):
    """Drain saved reports independently of Gmail reads and clip uploads."""
    while not stop.is_set():
        wake.wait(30)
        wake.clear()
        if stop.is_set():
            return
        try:
            while not stop.is_set():
                result = request_json(url, key, 'reports/process', b'{}', 'application/json')
                if not result.get('processed'):
                    break
                print(f'Report {result["id"][:12]}: {result["reportStatus"]}', flush=True)
        except (RuntimeError, OSError):
            print('Report worker could not reach the website. Saved clips will stay available.', flush=True)


def poll_inbox(args, password, key, state):
    # readonly=True issues EXAMINE. BODY.PEEK preserves the Seen flag.
    with imaplib.IMAP4_SSL('imap.gmail.com', timeout=60) as inbox:
        inbox.login(args.email, password)
        status, _ = inbox.select('INBOX', readonly=True)
        if status != 'OK':
            raise RuntimeError('Could not examine inbox')
        status, data = inbox.uid('search', None, 'FROM', f'"{args.email}"', 'SUBJECT', '"Person Detected"', 'SINCE', args.since)
        if status != 'OK':
            raise RuntimeError('Could not search camera alerts')
        # Scan matching UIDs oldest-first so a backlog cannot starve older alerts.
        # The fingerprint table preserves existing deletion/dedup decisions.
        validity = inbox.response('UIDVALIDITY')[1][0] if hasattr(inbox, 'response') else b'unknown'
        checked = 0
        state.execute('CREATE TABLE IF NOT EXISTS messages (mailbox TEXT, uid TEXT, PRIMARY KEY(mailbox, uid))')
        for uid in data[0].split():
            mailbox = args.email + ':' + (validity or b'unknown').decode()
            uid_text = uid.decode()
            if state.execute('SELECT 1 FROM messages WHERE mailbox=? AND uid=?', (mailbox, uid_text)).fetchone():
                continue
            if checked >= 50: break  # Continue the backlog on the next polling cycle.
            checked += 1
            status, size_data = inbox.uid('fetch', uid, '(RFC822.SIZE)')
            size_text = b' '.join(item for item in size_data if isinstance(item, bytes))
            match = re.search(rb'RFC822.SIZE (\d+)', size_text)
            if status != 'OK' or not match:
                continue
            if int(match[1]) > RAW_LIMIT:
                state.execute('INSERT OR IGNORE INTO messages VALUES (?,?)', (mailbox, uid_text)); state.commit()
                continue
            status, content = inbox.uid('fetch', uid, '(BODY.PEEK[])')
            raw = next((item[1] for item in content if isinstance(item, tuple)), None)
            if status != 'OK' or not raw:
                continue
            fingerprint = hashlib.sha256(raw).hexdigest()
            if state.execute('SELECT 1 FROM processed WHERE fingerprint=?', (fingerprint,)).fetchone():
                state.execute('INSERT OR IGNORE INTO messages VALUES (?,?)', (mailbox, uid_text)); state.commit()
                continue
            try:
                metadata, video = parse_camera_email(raw, args.email, args.timezone)
                result = process(metadata, video, args, key)
            except ValueError:
                state.execute('INSERT OR IGNORE INTO processed VALUES (?,0)', (fingerprint,)); state.commit()
                state.execute('INSERT OR IGNORE INTO messages VALUES (?,?)', (mailbox, uid_text)); state.commit()
                print('Skipped a message that did not meet the camera attachment requirements.')
                continue
            if not args.dry_run:
                state.execute('INSERT OR IGNORE INTO processed VALUES (?,1)', (fingerprint,))
                state.execute('INSERT OR IGNORE INTO messages VALUES (?,?)', (mailbox, uid_text)); state.commit()
            if args.dry_run:
                return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='https://parcelsentinel.stephen122204.workers.dev')
    parser.add_argument('--email', default='csce483gate@gmail.com')
    parser.add_argument('--timezone', default='America/Chicago')
    parser.add_argument('--since', default=datetime.now(ZoneInfo('America/Chicago')).strftime('%d-%b-%Y'), help='Oldest email date, e.g. 23-Oct-2026')
    parser.add_argument('--reanalyze-existing', action='store_true', help='Replace outdated analyses of retained clips once per report version; never import missing clips')
    parser.add_argument('--watch', action='store_true', help='Keep checking for camera mail and processing saved reports')
    parser.add_argument('--poll-seconds', type=int, default=5, choices=range(5, 301), metavar='5–300',
                        help='Seconds between inbox checks in watch mode (default: 5)')
    parser.add_argument('--use-keychain', action='store_true', help='Read previously saved project credentials from macOS Keychain')
    parser.add_argument('--file', type=Path, help='Upload one local MP4 instead of reading Gmail')
    parser.add_argument('--timestamp', help='Timezone-qualified camera event time, required with --file')
    parser.add_argument('--camera', default='Front Door')
    parser.add_argument('--rotation', type=int, choices=(0, 90, 180, 270), default=0, help='Clockwise rotation for sampled frames only')
    parser.add_argument('--dry-run', action='store_true', help='Prepare one local contact sheet without uploading or calling AI')
    parser.add_argument('--output', default='.camera-pilot/preview')
    args = parser.parse_args()
    if args.reanalyze_existing and args.watch:
        parser.error('--reanalyze-existing is a one-time operation, not watch mode')
    parsed = urlparse(args.url)
    if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1')):
        parser.error('Use HTTPS, except for a localhost test')
    if parsed.path not in ('', '/') or parsed.query or parsed.fragment or parsed.username or parsed.password:
        parser.error('Use the workspace origin without a path or embedded credentials')
    args.url = args.url.rstrip('/')
    key = '' if args.dry_run else os.environ.get('CAMERA_INGEST_KEY') or (keychain_secret('ParcelSentinel ingestion', args.url) if args.use_keychain else getpass.getpass('Workspace ingestion key (hidden): '))
    if not args.dry_run:
        status = request_json(args.url, key, 'status')
        if not status['ingestionEnabled']:
            raise RuntimeError('Enable ingestion before starting the camera bridge.')
    if args.file:
        if not args.timestamp or not datetime.fromisoformat(args.timestamp).tzinfo:
            parser.error('--file requires --timestamp with a timezone')
        if args.file.stat().st_size > VIDEO_LIMIT:
            raise ValueError('File exceeds 8 MiB')
        process({'camera': args.camera, 'timestamp': args.timestamp, 'detection': 'Person Detected'}, args.file.read_bytes(), args, key)
        return
    password = os.environ.get('CAMERA_GMAIL_APP_PASSWORD') or (keychain_secret('ParcelSentinel Gmail bridge', args.email) if args.use_keychain else getpass.getpass('Project Gmail app password (hidden; not saved): '))
    state_dir = Path('.camera-pilot'); state_dir.mkdir(mode=0o700, exist_ok=True)
    report_stop = threading.Event()
    args.report_wake = threading.Event()
    if args.watch and not args.dry_run:
        args.report_wake.set()  # Pick up previously queued reports at startup.
        threading.Thread(target=run_reports, args=(args.url, key, args.report_wake, report_stop),
                         daemon=True).start()
    try:
        with sqlite3.connect(':memory:' if args.reanalyze_existing else state_dir / 'bridge.sqlite3') as state:
            state.execute('CREATE TABLE IF NOT EXISTS processed (fingerprint TEXT PRIMARY KEY, accepted INTEGER NOT NULL)')
            while True:
                delay = args.poll_seconds
                try:
                    if not args.watch and not args.dry_run:
                        for _ in range(10):
                            if not request_json(args.url, key, 'reports/process', b'{}', 'application/json').get('processed'):
                                break
                    if not poll_inbox(args, password.replace(' ', ''), key, state) or not args.watch:
                        break
                except StorageFull as error:
                    if not args.watch:
                        raise
                    print(str(error), flush=True)
                    delay = max(delay, 30)
                except (RuntimeError, OSError, imaplib.IMAP4.error):
                    if not args.watch:
                        raise
                    delay = max(delay, 30)
                    print(f'Import connection interrupted. Retrying in {delay} seconds.', flush=True)
                time.sleep(delay)
    finally:
        report_stop.set()
        args.report_wake.set()


if __name__ == '__main__':
    try:
        main()
    except StorageFull as error:
        print(error)
    except KeyboardInterrupt:
        print('\nBridge stopped.')
    except (RuntimeError, ValueError) as error:
        print(str(error), file=sys.stderr); sys.exit(1)
    except Exception:
        print('Bridge stopped after a connection or decoding error. Check network access, the app password, and the input clip. No mailbox changes were made.', file=sys.stderr); sys.exit(1)
