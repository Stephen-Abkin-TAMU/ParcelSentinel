# Camera archive and reports

Reolink sends person-detection video alerts to the project Gmail account. A
read-only bridge on a Mac uploads each clip to the website's private Cloudflare
storage, and the Worker writes a short report for it with Llama 3.2 11B Vision on
Workers AI.

## Storage and limits

- Clips are never deleted automatically. Originals, sampled frames and reports
  stay until a signed-in viewer deletes them.
- Storage reserves up to 900,000,000 bytes, counting video, frames and a 32 KiB
  metadata allowance per event. This stays below the 1 GB limit of the free
  SQLite Durable Object. A full archive refuses new clips with HTTP 507 and keeps
  every existing clip. The bridge retries after space is freed.
- Each original is at most 8 MiB and 300 seconds. Analysis uses at most six
  frames from the first 30 seconds, sent as one contact sheet of at most 1 MiB.
- The website allows 100 event-report attempts per UTC day, one per event, at
  120 output tokens each. Failed attempts count and are not retried
  automatically. Clips keep saving when the allowance is used up or AI is off,
  and their reports wait in a queue. Queue claims and budget reservations are
  transactional, so two requests cannot process the same event.
- The master report covers the latest five saved clips by event time, shown
  oldest to newest. It is generated on request, cached for that set of clips,
  and limited to ten attempts per UTC day at 240 output tokens each. It
  summarizes the event reports rather than the videos.
- The same video bytes are never imported twice, and a deleted clip is never
  imported again. Deleting a clip frees storage but does not restore the daily
  AI allowance.
- The library API returns up to 50 events per page, newest first. Search covers
  the events loaded in the browser. Counts cover the whole archive.

## Running the bridge

```sh
.venv/bin/python -u scripts/camera_bridge.py --use-keychain --watch
```

Watch mode checks Gmail again about five seconds after each scan. Use
`--poll-seconds` to change the interval and `--since DD-Mon-YYYY` to backfill
older mail. The bridge scans matching messages oldest first and records handled
messages and content fingerprints in the ignored `.camera-pilot/bridge.sqlite3`.
Keep that file across restarts. The Worker saves each clip before the model runs,
so a clip plays on the website while its report is prepared. The report worker
wakes for new uploads and checks queued work every 30 seconds when idle.
Connection failures and a full archive are retried after at least 30 seconds.

The Mac must stay awake with the bridge running. Cloudflare does not poll Gmail
itself, and no auto-start service is installed. Credentials come from two
Keychain entries: `ParcelSentinel Gmail bridge` (project email as account) and
`ParcelSentinel ingestion` (production origin as account). Secrets never appear in
source files or command arguments.

Gmail access is read-only: IMAP EXAMINE and BODY.PEEK only. The bridge never
sends, drafts, deletes, marks read, labels, archives or moves mail. Deleting a
clip on the website leaves Gmail and local downloads unchanged.

## Access

Google sign-in restricts viewing to csce483gate@gmail.com (see
[GOOGLE_SIGNIN.md](GOOGLE_SIGNIN.md)). The ingestion key can upload clips, read
collection status, process one queued report and reanalyze a saved clip. It
cannot read clips. Deleting a clip and generating a master report need a signed-in,
same-origin request.

## Report rules

Event reports are one or two short sentences about the visible action. A
formatter keeps at most two complete sentences and 60 words and drops
recording boilerplate and frame-by-frame narration. Master reports keep at most
three sentences and 90 words. Review the original clip when an action is
unclear.

For the Front Door camera, the prompt names the wooden cabinet ParcelSentinel and
asks for one sentence about the main action, including clothing and parcel
colors when they are clear. Summaries then start with one label:

- **Passerby:** for a walk-by with no contact.
- **Cabinet interaction:** for other contact with the cabinet.
- **Keypad activity:** for visible keypad use, while the website checks the Pi
  journal for repeated denied PINs.
- **THIEF! Possible tampering.** for a possible tampering alert.

A tampering alert needs one of two kinds of evidence. From the camera, the model
must report repeated force on the cabinet with the keypad untouched, at two
sampled times at least three seconds apart. From the Pi journal, a keypad event
is upgraded when denied PIN attempts span at least three minutes around the
clip, with no gap over a minute. An opening, granted access or controller
reconnect breaks the series. This check runs only when `DEVICE_INGEST_KEY` is
configured. A raw "THIEF!" from the model without that evidence is reported as a
cabinet interaction.

## Reanalyzing saved clips

`--reanalyze-existing` scans the inbox once (up to 50 matching messages) and
resubmits the original bytes and new samples to
`POST /api/live/reports/reanalyze`. The video digest, camera and timestamp must
match a saved clip. Only a report written with an older prompt version is
replaced, once per version, and the daily allowance still applies. It never
creates missing events or restores deleted ones, and it does not change the
original video. It uses temporary local state, so do not combine it with
`--watch`.

```sh
.venv/bin/python scripts/camera_bridge.py --since 23-Oct-2026 --use-keychain --rotation 0 --reanalyze-existing
```

For a failed Front Door report, a reanalysis request with
`Prefer: retry-failed-report` asks once per version for a plain description. If
that also fails, the report shows the camera's person alert and marks the visual
analysis inconclusive.

## Configuration

The camera archive lives in the `pilot-v1` Durable Object on the
`CAMERA_EVENTS` binding. Production needs `SESSION_SECRET`, `GOOGLE_CLIENT_ID`,
`CAMERA_INGEST_KEY`, the accepted Meta Llama terms on the Cloudflare account, and
`CAMERA_INGEST_ENABLED` and `CAMERA_AI_ENABLED` set to `true` in `wrangler.jsonc`.
Previews keep ingestion and AI off. A local Wrangler AI binding can call the real
service, so keep `CAMERA_AI_ENABLED=false` locally unless you mean to run real
inference.

References: [Workers AI model](https://developers.cloudflare.com/workers-ai/models/llama-3.2-11b-vision-instruct/),
[Workers AI pricing and daily reset](https://developers.cloudflare.com/workers-ai/platform/pricing/),
[Durable Object limits](https://developers.cloudflare.com/durable-objects/platform/limits/).
