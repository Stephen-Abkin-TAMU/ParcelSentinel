# Send Pi events to the website

This covers one project box, its local event journal, and the package status
in the authenticated Cabinet tab.

## Activate

1. Deploy the Worker through the GitHub `main` deployment. The
   `CAMERA_EVENTS` binding hosts a separate `device-events-v1` object, so no
   migration or new infrastructure is needed.
2. Create a dedicated random secret of at least 32 characters. Configure it as
   `DEVICE_INGEST_KEY` in Cloudflare Worker secrets (or `npx wrangler secret put
   DEVICE_INGEST_KEY`). Use the same value for the Pi uploader. Do not reuse the
   session or camera ingestion keys. Never commit it or paste it in logs.
3. Update the Pi checkout and restart its controller to produce
   `device-events.db`. The default path is beside its credential database, and
   `PARCELSENTINEL_EVENTS_DB` overrides it. The controller startup log shows
   the actual path. Leave the controller running, because the uploader uses no
   serial port.
4. In a second Pi terminal, run these commands from the repository root.

```bash
read -rsp 'Device ingestion key: ' DEVICE_INGEST_KEY; echo
export DEVICE_INGEST_KEY
python3 scripts/device_uploader.py \
  --database /var/lib/parcelsentinel/device-events.db \
  --url https://parcelsentinel.stephen122204.workers.dev \
  --once
```

Replace the database path with the controller's actual path. Run as the same
OS user as the controller, with read/write access to the database. A mistyped
path fails instead of creating another database. `--once` uploads at most 50
records, so remove it for continuous backlog processing and ongoing uploads.
The terminal must stay open, because no auto-start service is installed.

5. Sign into the website and open Cabinet. Package status refreshes every 10
   seconds. Perform a package placement and removal to check both states. The
   authenticated device API exposes the 50 most recently stored events and
   their device timestamps.

## Cabinet load readings

Cabinet uses a fresh load reading or the last package event from the Pi
journal. Without usable data, the display defaults to **Package not there**.
A controller link change invalidates the last package event until new
evidence arrives. The ESP32 decides presence
from filtered weight using 200 g for placement, 100 g for removal, and a 500 ms
settling window.

A Pi-side sensor adapter can send a current load reading with any batch,
including an empty batch, using the device credential. The journal uploader
sends event batches.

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
marks it stale after 75 seconds. Include `package_weight_g` only if the device has an
independent weight for that parcel. The existing load cells report the combined
platform load. The current Pi uploader does not yet send live load samples.

## Closed-door coverage

A healthy door monitor can send `door_closed_window: {"from": "...", "through": "..."}`
with an authenticated event batch. Both values are observed ISO 8601 timestamps
with a timezone. Keep the same start time while continuously observing a
closed door. Begin a new window after an opening, controller restart, or sensor
link interruption. The website keeps the latest 32 windows and accepts
completed coverage through the current time. Synchronize the camera and Pi
clocks to compare timestamps. The current uploader sends journal events and
heartbeats. A heartbeat supplies no door coverage.

## Behavior and limits

- POST `/api/device/events` needs the dedicated Bearer key, and GET needs a
  Google viewer session. Neither credential grants the other's access. Camera
  AI never receives these records. The camera archive reads them only to confirm
  sustained failed keypad attempts (see [CAMERA_PILOT.md](CAMERA_PILOT.md)).
- Strict allowlisted fields exclude PINs, credential hashes and unknown events.
  Batches contain up to 50 events/64 KiB. Duplicate IDs are acknowledged without
  duplicating history; different content under an existing ID is rejected.
- The uploader marks only acknowledged records in its `uploaded_events` table.
  Network errors, crashes before acknowledgement and restarts retry unsent
  records. Local history is retained. It sends an empty batch every 30 seconds
  when idle, which records uploader contact, not hardware health.
- The cloud stops accepting new records at 100,000 entries. Existing records
  remain; the uploader retains unacknowledged data and reports failure. Local
  journal capacity is also 100,000. Nothing is deleted automatically, so agree
  on archiving before unattended long-term use.
- Local journal records queued in memory can be lost at power failure; upload
  retries protect records already committed to SQLite. A full journal or disk
  error still needs operator attention in controller logs.
- Use only one uploader per box, with an HTTPS production origin. Redirects
  are refused. Its checkpoint belongs to that cloud archive, so changing the
  target deployment or resetting cloud storage needs a deliberate replay plan.
- If uploads fail, check the dedicated secret, deployment, database permissions
  and connection. The uploader deliberately omits secret/header/body content
  from errors. Failed requests never instruct the controller to unlock.

## Verification

`npm run test:device` covers credentials, schema rejection, concurrent retries,
conflicting IDs and capacity. Python unittest discovery covers retry after
failure, restart checkpoints, preserved history and redirect refusal. Both are
included in `npm run test:integration`. These tests use fixtures, not real events.

For a physical check, upload a real cycle, interrupt the Internet connection,
perform another cycle, reconnect, and confirm those records arrive once.
