# Camera archive and reports

## Current behavior


- No lifetime clip-count cap and no automatic deletion. Originals, sampled images, and reports stay until viewer-confirmed deletion.
- Storage reserves up to 900,000,000 bytes including video, frames, and a 32 KiB metadata allowance per event. This leaves headroom below the free SQLite Durable Object's 1 GB limit. Actual Cloudflare/account limits still apply; no paid plan is enabled. A full archive refuses new clips with HTTP 507 and keeps all existing clips. The bridge waits and retries after the user frees space.
- Each original is at most 8 MiB and 300 seconds. Samples use at most six frames in the first thirty seconds, a contact sheet of at most 1 MiB, and bounded 4K/2,400-frame decoding. The full original remains available.
- Up to 100 event-report attempts per UTC day, one attempt per event, at most 120 output tokens. This is an application call allowance, not a guarantee about Cloudflare's shared free neuron allocation. Failed attempts consume allowance and are not retried automatically.
- Clips continue saving when the daily report allowance is exhausted or AI is disabled. Reports are queued and processed by the bridge when enabled allowance becomes available. A queue claim and budget reservation are transactional, so concurrent requests cannot double-process an event. An interrupted in-flight report may remain pending and requires investigation; it is not blindly retried.
- The master report uses the latest five retained clips by event time, presented oldest to newest. It is generated on request, cached for its source set, and limited to ten attempts per UTC day at 240 output tokens each. It summarizes event reports rather than rewatching originals. Missing reports are labeled.
- Duplicate video bytes and previously deleted digests are never reimported, including during inbox rescans. Deletion frees storage but does not reset the daily AI budget.
- Library API pages contain up to 50 events ordered newest-first. The website loads additional pages on demand; search covers loaded events. Counts cover the entire archive. Master selection uses the chronological index independently of the displayed page.

## Bridge operation

Run from the repository with the existing local virtual environment:

```sh
.venv/bin/python -u scripts/camera_bridge.py --use-keychain --watch
```

Watch mode checks Gmail again about five seconds after each successful scan. Use
`--poll-seconds` to change the interval and `--since DD-Mon-YYYY` to backfill
older mail. It scans matching UIDs oldest-first and records handled UIDs with
UIDVALIDITY and content fingerprints. The Worker stores each clip and contact
sheet before the report worker calls the model. The report worker wakes for new
uploads and checks saved work every 30 seconds when idle. The visible website
refreshes camera activity every five seconds, including while a clip plays.
Report details show when the clip was saved and when analysis finished. Camera
recording and SMTP delivery happen before the inbox check and can add delay.
The bridge retries connection failures and storage exhaustion after at least
30 seconds.

The Mac must remain awake and the process must remain running. Cloudflare hosts storage, the site, and AI; it does not independently poll Gmail. No auto-start service or scheduled task is installed. The existing Keychain entries are `ParcelSentinel Gmail bridge` (project email as account) and `ParcelSentinel ingestion` (production origin as account). Secrets never enter source files or command arguments. Local dedup state is in ignored `.camera-pilot/bridge.sqlite3`; keep it across restarts.

## Security and report evidence

Google SSO restricts viewing to csce483gate@gmail.com. The ingestion key authorizes uploads, status, processing one queued report, and explicitly reanalyzing an outdated retained clip; it cannot read private clips. All viewer writes require a same-origin signed session. See [GOOGLE_SIGNIN.md](GOOGLE_SIGNIN.md).

Gmail stays strictly read-only: IMAP EXAMINE and BODY.PEEK only. No send, draft, delete, mark-read, label, archive, or move operation is implemented. Deleting website clips never changes Gmail or local downloaded copies.

New event reports target one or two short sentences about the visible action and setting. For the Front Door camera, the prompt identifies the wooden delivery cabinet as ParcelSentinel and asks the model to describe visible package placements and removals. Opening the cabinet or carrying a box nearby is insufficient evidence of a delivery. A complete-sentence formatter enforces two sentences and 60 words and filters out recording boilerplate and numbered-frame narration. Master reports target two or three sentences, bounded at 90 words. Review the original clip when an action is ambiguous. Physical lock authority remains with the cabinet controller.

Front Door summaries begin with **Passerby:** for a visible walk-by and
**Cabinet interaction:** for ordinary contact. **THIEF!** marks possible
tampering. The camera path requires repeated pulling, prying, or forcing at
sample times at least three seconds apart, with the top keypad visible and
untouched. The keypad path requires a visible keypad interaction and a series
of denied PIN attempts spanning at least three minutes in the device journal.
An opening, granted access, controller reconnect, or gap of more than a minute
breaks the series. The camera emails show short clips, so longer keypad checks
depend on the Pi journal feed.

### Correcting outdated analyses

The explicitly invoked `--reanalyze-existing` bridge option performs a one-time read-only inbox scan (up to 50 matching messages). It resubmits original bytes and newly upright samples to `POST /api/live/reports/reanalyze`. This endpoint requires the ingestion credential and enabled ingestion, cannot read media, and cannot create missing events or restore tombstones. Identical video digest plus matching camera/timestamp are required. Only an outdated analysis version is replaced, once per version; repeats do not spend another AI call. Pending analyses cannot be replaced. Daily budgets still apply, excess work queues, and deletions during inference win. The old incorrect report is cleared while replacement is queued; original video bytes stay untouched. A reanalysis scan uses temporary local dedup state, preserving the continuous bridge's database. Do not use it with `--watch`.

For a failed Front Door report, an authorized reanalysis request with
`Prefer: retry-failed-report` can run a plain description once per version.
It uses the same daily budget and leaves completed reports alone.
If recovery still fails, the report shows the camera's person alert and marks
the visual analysis inconclusive.

```sh
.venv/bin/python scripts/camera_bridge.py --since 23-Oct-2026 --use-keychain --rotation 0 --reanalyze-existing
```

## Configuration and verification

Existing namespace `pilot-v1` is preserved. The first request upgrades metadata counters and the event-time index without deleting clips or tombstones. SESSION_SECRET, GOOGLE_CLIENT_ID, CAMERA_INGEST_KEY, approved Meta terms, and existing production activation flags stay in place. Previews keep ingestion and AI disabled. No infrastructure migration or paid upgrade is needed.

Tests cover imports beyond five, pagination of 123 retained records, latest-five master selection, concurrent daily reservations, rollover/queued processing, storage refusal without eviction, deletion releasing bytes, old deletion tombstones, read-only UID handling, authorization, and media ranges. Browser verification uses the supported browser tools rather than the CDP harness.

Sources: [Cloudflare storage limits](https://developers.cloudflare.com/durable-objects/platform/limits/), [Workers AI free allocation and UTC reset](https://developers.cloudflare.com/workers-ai/platform/pricing/).

## Historical five-event setup validation (superseded limits)

The initial test imported five clips successfully, then stopped. The user subsequently deleted all five website clips. This archive implementation supersedes that initial lifetime cap. The original validation record follows for provenance; its old limits and saved counts are historical.

## Validation record

- Seventeen automated Worker tests pass: existing routes, private access, credential separation, concurrent five-event cap, content deduplication, ranged video retrieval, provider-failure behavior, evidence validation, saved prose recovery without another AI call, deletion authorization/cleanup/dedup, deletion during inference, master source selection/cache/concurrency, master failure/call limit, deletion during master generation, repetition/truncation cleanup without new inference, and editorial revision authorization, original/provenance preservation, stale/invalid edits, deletion protection, and zero-inference editing.
- Production has five concise, editorially revised event summaries, with original prose preserved and edits labeled. Three exploratory model rewrite calls produced filler; the final saved edits use only actions in the original text and require no inference. The regenerated master uses Workers AI over all five revised summaries. Three master calls have been used in total, leaving seven; its repetitive tail is normalized to four sentences without another call. Source coverage remains five of five, and all clips remain intact.
- Local isolated SQLite integration verified deletion removes the record and cached master while preserving the lifetime budget. Browser checks verified master generation with an explicitly labeled mock, source links, deletion-dialog cancellation, and the empty state after an API deletion. Real production clips were not deleted.
- Three bridge tests pass: sender/subject/timezone parsing, strictly read-only IMAP command use, and refusal to redirect credentials.
- Real received 24.9-second MP4: six frames extracted successfully (0, 2.025, 3.925, 5.925, 7.925, 9.825 seconds); original stored/retrieved byte-for-byte through the local SQLite Durable Object. Byte-range response matched source bytes.
- Cloudflare deployment dry-run and branch preview build pass. Production secrets, approved model terms, private sign-in, and actual model inference are verified. All four originals were retrieved byte-for-byte by digest; an authenticated range request returned the correct 1,024 bytes. Production browser playback reached ready state 4 and advanced through the 24.9-second clip. A downloaded text report matched the displayed event summary and evidence limitations.
- The first inference returned prose instead of the requested JSON. Its saved summary was recovered without another inference call; its unreliable frame-by-frame claims were discarded. Later prompts request a short paragraph with a 200-token output ceiling (the first request used 600). Three Gmail imports returned ready reports with this prompt. These are real model outputs, still unreviewed and not a visual-accuracy benchmark.
- Keychain credential retrieval and read-only Gmail ingestion succeeded. The subsequent polling cycle collected the fifth event and exited at the cap. When the cap is reached the bridge exits, and additional clips are not uploaded. Existing reports remain available.

Run `npm run test:auth`, `npm run test:camera`, `npm run test:bridge`, syntax checks, the existing demo smoke test (or supported browser-tool equivalent), and `npm exec wrangler deploy -- --dry-run`. Local Wrangler AI bindings can call the real service even in local mode; keep `CAMERA_AI_ENABLED=false` unless explicitly running a real inference test.

References: [Workers AI model](https://developers.cloudflare.com/workers-ai/models/llama-3.2-11b-vision-instruct/), [free AI allocation](https://developers.cloudflare.com/workers-ai/platform/pricing/), [Durable Object limits](https://developers.cloudflare.com/durable-objects/platform/limits/).

### Continuous archive validation — October 23, 2026

All 28 automated checks passed: four authentication, twenty camera, and four read-only bridge tests. Coverage includes more than five concurrent imports, 123 retained records across pages, latest-five master selection, daily AI rollover and queued processing, storage exhaustion without eviction, deletion releasing storage, and tombstones preventing re-import. Syntax checks, whitespace checks, and Wrangler deployment dry run passed. Supported browser control replaced the CDP smoke harness: a clearly labeled local fixture loaded 50 then all 60 library records, retained only five master sources, and fit a 390-pixel mobile frame without horizontal overflow. These fixtures are UI tests, not real AI reports.

### Detailed report presentation — October 23, 2026

The new paragraph style expands event output to 450 tokens and master output to 700 tokens; daily call counts and retention stay unchanged. The master formatter now preserves up to eight complete sentences and 220 words, removes list numbering, and still drops duplicate/truncated tails. All 28 automated checks pass, including a six-sentence report over the former word limit and numbered-response cleanup. Syntax, whitespace, and deployment dry run pass. Supported browser checks replace the CDP harness: the longer paragraph fits a 390-pixel frame, and neither the sidebar nor the empty library offers the sample walkthrough. Demo files and the protected route remain intact.

### Video preview posters — October 23, 2026

The dashboard derives a JPEG poster from the first image tile in each existing private contact sheet, excluding its timestamp strip. Posters cover old and new clips without re-upload, extra storage, or inference. The original video remains paused at zero until Play. All 28 existing checks, JavaScript syntax, whitespace, and deployment dry run pass. Supported browser control replaces CDP verification: a labeled six-color fixture displays only its first image tile before playback, including at mobile width.

Preview verification also found that contact sheets carry a separate analysis rotation. Posters trim the bridge's green padding and undo that saved rotation so they match original playback orientation. A rotated, letterboxed fixture was checked upright before playback at mobile width; no original media is changed.

### Compact collection status — October 23, 2026

The normal status strip shows only the clip count and used/available storage between the existing divider lines. Bridge requirements, processing allowances, and evidence notes remain under Details. Paused uploads, full storage, queued reporting, and connection failures get contextual notices. The page-level Refresh control is removed; the existing 30-second automatic refresh remains, with error copy explaining automatic retry. All 28 regression checks, JavaScript syntax, whitespace, and deployment dry run pass. Supported browser smoke checks replace CDP: compact row fits 390 pixels, expandable details work, and the connection-error state references automatic retry rather than a removed control.

### Softer report surfaces — October 23, 2026

Event, master, and empty-state cards use a pale green-white surface with faint borders. Ready master reports no longer show a disabled status button; coverage is concise, sources and inference notes sit under Report details, and downloads are quiet text controls. Source navigation and report contents remain unchanged. All 28 regression checks, syntax, whitespace, and Wrangler dry run pass. Supported browser checks replace CDP: desktop appearance, mobile overflow at 390 pixels, expanding source/details sections, and following a source to its event all pass.

## Brief-report correction verification — October 23 evening

Thirty-three automated auth/camera/bridge checks pass, including image-byte transport, general-action prompting, concise formatting, reanalysis authorization/idempotence, daily-budget queuing, and deletion during replacement inference. Syntax, whitespace, and deployment dry run pass. A real 24.9-second clip produced six unrotated samples spanning 0–24.725 seconds. Real Workers AI diagnostics identified the raised-hand gesture; some outputs still guessed gesture purpose or room type, so these are unreviewed interpretations rather than validated action recognition. All eight retained clips were reanalyzed once; deleted clips were skipped. Originals remain intact. Supported browser checks replace the CDP harness: the authenticated library and protected demo still load, and the waving event now has a short general-action report. The bridge was restarted with rotation 0. Mechanical removal of recording-related opening phrases also applies to these saved brief reports without another AI call.

### User-requested regeneration after the direct-action prompt update

Report style `activity-v6-direct-actions` enables the explicitly requested rerun under the final direct-action wording. All eight retained events were attempted: six returned summaries; the 19:11:06 and 19:13:24 events failed format checks. The successful results still contain recognition errors and recording-related wording, including an incorrect description of the 18:24 waving event. This test is evidence that prompt/rotation changes alone have not solved visual accuracy; do not describe these reports as verified. The main library displays the outcomes, and the latest-five master has only three completed source reports. No clips or mailbox messages were deleted. All 24 camera regression checks pass for the version change.
