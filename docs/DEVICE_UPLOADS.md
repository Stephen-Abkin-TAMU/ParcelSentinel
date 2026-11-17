# Send Pi events to the website

Implemented November 16, 2026; production activation and Pi verification pending.
Scope: one project box, its existing local event journal, and a read-only
Box activity panel on the authenticated overview. No automatic classification,
camera correlation or remote lock controls are needed for this step.

## Activate

1. Deploy the updated Worker/static assets through the existing GitHub main
   deployment. The existing CAMERA_EVENTS binding hosts a separate
   `device-events-v1` object; no migration or new infrastructure is required.
2. Create a dedicated random secret of at least 32 characters. Configure it as
   `DEVICE_INGEST_KEY` in Cloudflare Worker secrets (or `npx wrangler secret put
   DEVICE_INGEST_KEY`). Use the identical value for the Pi uploader. Do not reuse
   Google session or camera ingestion keys. Never commit it or paste it in logs.
3. Update the Pi checkout and restart its controller to produce
   `device-events.db`. The default path is beside its credential database;
   `PARCELSENTINEL_EVENTS_DB` overrides it. Check the controller startup log for
   the actual path. Leave the controller running; the uploader uses no serial port.
4. In a second Pi terminal, from the repository root and activated venv:

```bash
read -rsp 'Device ingestion key: ' DEVICE_INGEST_KEY; echo
export DEVICE_INGEST_KEY
python scripts/device_uploader.py \
  --database /var/lib/parcelsentinel/device-events.db \
  --url https://parcelsentinel.stephen122204.workers.dev \
  --once
```

Replace the database path with the controller's actual path. Run as the same
OS user as the controller, with read/write access to the database. A mistyped
path fails instead of creating another database. `--once` uploads at most 50
records, so remove it for continuous backlog processing and ongoing uploads.
The terminal must remain running; an auto-start service is not installed.

5. Sign into the website and open Overview. Box activity refreshes every 30
   seconds and shows the 50 most recently stored events, newest received first.
   Perform a keypad/door/package cycle and check the recorded timestamps and
   events. Server receipt time may differ from Pi event time during a backlog.

## Cabinet load readings

The Cabinet tab uses the same signed-in device feed. A Pi-side sensor adapter
can send a current load reading with any batch, including an empty batch, using
the existing device credential. The Pi journal uploader works with its existing
event-only payload.

```json
{
  "events": [],
  "load": {
    "measured_at": "2026-11-17T18:30:00Z",
    "package_present": true,
    "total_load_g": 870
  }
}
```

Use the time the controller sampled the sensor. Send a valid sample every
30 seconds while the sensor is healthy. The API keeps one latest sample and
marks it stale after 75 seconds. The tab shows unknown presence for stale or
missing readings. Include `package_weight_g` only if the device has an
independent weight for that parcel. The existing load cells report the combined
platform load. The current Pi uploader does not yet send live load samples.

## Closed-door coverage

A healthy door monitor can send `door_closed_window: {"from": "...", "through": "..."}`
with an authenticated event batch. Both values are observed ISO 8601 timestamps
with a timezone. Keep the same start time while continuously observing a
closed door. Begin a new window after an opening, controller restart, or sensor
link interruption. The website keeps the latest 32 windows and accepts
completed coverage through the current time. Synchronize the camera and Pi
clocks before using the one-minute check. The current uploader sends journal
events and heartbeats. A heartbeat supplies no door coverage.

## Behavior and limits

- Dedicated Bearer authentication is required for POST `/api/device/events`.
  Google viewer sessions are required for GET; neither credential grants the
  other's access. Camera AI does not receive or interpret these new records.
- Strict allowlisted fields exclude PINs, credential hashes and unknown events.
  Batches contain up to 50 events/64 KiB. Duplicate IDs are acknowledged without
  duplicating history; different content under an existing ID is rejected.
- The uploader marks only acknowledged records in its `uploaded_events` table.
  Network errors, crashes before acknowledgement and restarts retry unsent
  records. Local history is retained. It sends an empty batch every 30 seconds
  when idle so the website can report uploader contact, not hardware health.
- Last upload older than two minutes is labeled delayed. This says nothing
  about current door/latch state; displayed records are historical observations.
- The cloud stops accepting new records at 100,000 entries. Existing records
  remain; the uploader retains unacknowledged data and reports failure. Local
  journal capacity remains 100,000 too. No automatic deletion or infinite
  retention is promised; agree archival/retention before unattended long-term use.
- Local journal records queued in memory can be lost at power failure; upload
  retries protect records already committed to SQLite. A full journal or disk
  error still needs operator attention in controller logs.
- Use only one uploader per box, with an HTTPS production origin. Redirects
  are refused. Its checkpoint belongs to that cloud archive: changing target
  deployments or resetting cloud storage requires a deliberate replay plan.
- If uploads fail, check the dedicated secret, deployment, database permissions
  and connection. The uploader deliberately omits secret/header/body content
  from errors. Failed requests never instruct the controller to unlock.

## Verification

`npm run test:device` covers credentials, schema rejection, concurrent retries,
conflicting IDs and capacity. Python unittest discovery covers retry after
failure, restart checkpoints, preserved history and redirect refusal. Both are
included in `npm run test:integration`. These tests use fixtures, not real events.

For physical acceptance: upload a real cycle, interrupt Internet, perform
another cycle, reconnect, and confirm those records arrive once. Stop the
uploader for over two minutes and verify the delayed indicator. Keep cloud
activation and this physical acceptance distinct from software tests.

Local validation November 16: 33 website/API tests, eight bridge/uploader tests
and 39 controller tests passed. Five firmware simulator tests remain skipped
without a C++ compiler. Wrangler deployment dry-run passed. Browser checks
passed for existing demo flows plus fixture-backed device-feed empty, populated,
delayed, error and sign-out states, text escaping and 390/768/1440px widths.
