# Camera event pilot

Status on October 23, 2026: production is active. Five original camera clips and five real Workers AI summaries are saved; four clips were collected directly through the read-only Gmail bridge. The fifth arrived at 18:22:06 CDT and the bridge stopped at the five-event cap. The website also provides a master report over these five event summaries. This process is not a login service; sleeping or shutting down the Mac interrupts ingestion.

## Flow and limits

Reolink → project Gmail → read-only Python bridge on a Mac/Pi → authenticated Worker ingestion → private SQLite Durable Object storage → one Workers AI call → the main dashboard at `/`.

- Five unique attachments **total**, not five per day. There is no automatic reset or retry. Duplicate MP4 bytes are deduplicated by SHA-256 even if the email timestamp changes.
- Original clip ≤8 MiB and ≤300 seconds; decoding is limited to 4K frames and 1,200 decoded frames per clip. Keep the original, including footage beyond the analysis window.
- Analyze at most six frames from the first 10 seconds. Contact sheet ≤1 MiB. One model invocation/event, ≤200 output tokens. Failed or unconfigured reports consume their slot.
- At most 40 MiB of original video plus 5 MiB of sampled images. Media is stored in 256 KiB chunks, below SQLite Durable Object key/value limits. This is small pilot storage, not a general video archive.
- Llama 3.2 11B Vision on Cloudflare Workers AI is the pilot model. Use the existing free allocation; do not enable paid usage. The event cap is the app's hard call limit, not a dollar-denominated Cloudflare account spending cap.
- The bridge polls every 60 seconds with `--watch`; default is one inbox scan. It checks the newest 50 matching messages since the chosen date and stops when the server/local five-event cap is reached. It does not change the camera's alert frequency.
- On the first newly saved event without a ready report, the bridge stops so setup failures do not consume the remaining slots.

Ten seconds is a reasonable initial analysis window for short pass-by events. It cannot establish that a longer delivery, pickup, or interaction was captured. Keep the full clip and revisit the window after real tests. Sampling does not analyze audio or continuous motion. Camera event time comes from the email; offsets are measured from the clip start, which may include pre-trigger footage.

## Security and evidence

The main website and fictional walkthrough now share Google SSO restricted to the verified account csce483gate@gmail.com. Every private API route, including video ranges and sampled images, checks its signed session. No footage or keys enter static assets or GitHub. See [Google sign-in and unified dashboard](GOOGLE_SIGNIN.md).

Use distinct random `SESSION_SECRET` and `CAMERA_INGEST_KEY` secrets of at least 32 characters. Seven-day viewing cookies are Secure, HttpOnly, SameSite=Lax, host-only, and bound to the production origin. The old workspace key and demo login are retired. Rotating the session secret invalidates existing sessions. The bridge key permits only ingest and budget/status checks, not reading clips.

Gmail access uses `select(..., readonly=True)` (IMAP EXAMINE), search, and `BODY.PEEK[]`. No STORE, marking read, label, delete, draft, send, or other mailbox mutation exists in the bridge. It reads the project app password from macOS Keychain with `--use-keychain`, or accepts a hidden prompt/environment variable on another host. No credential belongs in a committed file. Google app passwords grant broader mailbox capability than this code uses; consider OAuth read-only scopes for production. Exact sender/subject matching reduces accidental intake but is not cryptographic camera provenance.

UI text is inserted using `textContent`, not untrusted HTML. Reports accept bounded prose summaries or validated JSON. Prose does not create timestamped observations. Any structured observations must refer to sampled timestamps. Format validation does not verify visual accuracy; scene details can still be wrong. Camera labels are facts supplied by the detector; generated descriptions are explicitly unreviewed AI interpretation. Package sensors, lock state, identity, intent, and access authorization are unavailable. There is no physical lock-control route.

## Production setup and restart

1. Deploy the reviewed code through the existing GitHub `main` → Cloudflare build. Production activation switches are true after the approved setup. Branch previews and `npm run dev` keep both switches false.
2. Configure `SESSION_SECRET`, `GOOGLE_CLIENT_ID`, and the Google web client as documented in `GOOGLE_SIGNIN.md`; retain the existing `CAMERA_INGEST_KEY`. The setup Mac stores the ingestion key in Keychain under `ParcelSentinel ingestion`, with the production origin as account. The retired viewer key is no longer consumed.
3. The account owner must review and accept the [Meta license and acceptable-use requirements linked by Cloudflare](https://developers.cloudflare.com/workers-ai/models/llama-3.2-11b-vision-instruct/). That page documents the initial `prompt: "agree"` request. The user explicitly approved these terms and the account acceptance request succeeded on October 23. Do not repeat acceptance for another account without authorization.
4. Set `CAMERA_INGEST_ENABLED` and `CAMERA_AI_ENABLED` to `"true"` in `wrangler.jsonc` and deploy. Keeping this in source prevents a future build from unexpectedly reverting dashboard flags. No credentials belong in that file.
5. Run one received clip through the bridge and verify **both** original playback and a real generated report before enabling ongoing polling. This check is complete; all five slots are now occupied, including four direct Gmail imports.
6. Run the bridge on a Mac/Pi that stays awake. Cloudflare hosts the site and AI, but it does not pull Gmail on its own. Closing the process or sleeping the Mac stops new ingestion. The setup polling process has exited after filling the cap; no auto-start service or scheduled task is installed.

## Local bridge setup

```sh
python3 -m venv .venv
.venv/bin/pip install -r scripts/camera-requirements.txt
```

Prepare a local contact sheet without uploading or calling AI:

```sh
.venv/bin/python scripts/camera_bridge.py --file /absolute/path/event.mp4 \
  --timestamp 2026-10-23T17:26:17-05:00 --dry-run
```

Optional `--rotation 270` turns sampled frames counterclockwise for the sideways bench-test camera. Original video remains unchanged; use the orientation appropriate to the mounted camera. Output goes under ignored `.camera-pilot/preview/`.

Once production is configured, omit `--dry-run` to upload a local file. For Gmail, run:

```sh
.venv/bin/python scripts/camera_bridge.py --since 23-Oct-2026 --use-keychain --rotation 270
# After verifying the first report:
.venv/bin/python scripts/camera_bridge.py --since 23-Oct-2026 --use-keychain --rotation 270 --watch
```

Defaults: `csce483gate@gmail.com`, America/Chicago camera timezone, and the existing ParcelSentinel production origin. On the setup Mac, `--use-keychain` reads the saved credentials without repeated prompts. The Gmail service is `ParcelSentinel Gmail bridge`, account `csce483gate@gmail.com`. Without that option, hidden prompts collect the credentials. An app password must be created by the account owner. Optional environment variables: `CAMERA_INGEST_KEY`, `CAMERA_GMAIL_APP_PASSWORD`. No Gmail credentials are needed by Cloudflare.

The bridge's local dedup state lives in ignored `.camera-pilot/bridge.sqlite3`. Clearing it cannot bypass the server cap. A full pilot requires a deliberate storage/retention and budget decision before another batch; there is no public reset API. Authenticated viewers can delete website clips as described below. No automatic deletion has been scheduled.

Cloudflare branch builds use `wrangler preview`. The explicit `previews` block gives each branch its own Durable Object namespace, keeps ingestion/AI disabled, and does not supply production camera secrets. Do not add camera keys to shared Preview Base secrets. Production data must stay in the production namespace.

## Report writing style

Individual reports lead with what people or objects do, in one or two short sentences. Master reports combine the actions and meaningful changes across events. Both omit camera/recording/frame narration, decor, clothing, guessed locations, and generic filler. Sampling limits and model provenance remain in the surrounding UI.

For the requested revision of saved reports, `PATCH /api/live/events/:id/report` accepts a concise `summary` and the `expectedSummary` being replaced. A same-origin viewer session is required. A stale edit returns 409; a deleted clip returns 404. The original summary remains in the event record until deletion, and revised reports and downloads are explicitly marked as editorial revisions of existing text, with no new video analysis. Editing makes no AI call. Successful revisions clear the master, and the style version is included in its cache fingerprint. New visual reports use the activity-focused prompt directly.

## Delete clips and summarize the latest five

Each camera card has **Delete clip**. A confirmation identifies the clip and explains that the website video chunks, sampled image, and event report are permanently removed. Any cached master report is cleared. Gmail attachments and Mac downloads are not touched. A digest-only tombstone prevents the same email attachment being re-uploaded; deleting media never resets the lifetime five-event processing budget. In-flight event inference cannot restore a deleted record.

The **Master report** covers up to five latest retained clips by actual event time, in chronological order. Click **Generate master report** to synthesize the available individual AI summaries using the same Workers AI Llama model. With fewer than five clips it uses those available; missing event reports are explicitly marked. It does not re-watch video, establish identity across clips, or infer sensor/access state. Source links and a text download accompany the synthesis.

A report is cached for the exact source set, including report status/text. Page refresh does not trigger inference. After a source changes or is deleted, the UI requests generation for the current set instead of showing outdated text. Concurrent clicks share the pending result. Failed calls are not retried for unchanged sources. Up to four complete sentences and 90 words are retained; repeated sentences, the model preamble, explanatory notes, and incomplete trailing text are removed without another inference. The pilot allows at most ten master-report calls total, each capped at 350 output tokens, separately from the five per-clip calls. No paid upgrade is introduced. A report completing after its source was deleted is discarded.

Deletion and master generation require a viewer session and a same-origin request. Bridge credentials cannot perform either action. No existing production clip is deleted as part of shipping these controls.

## API

| Route | Authorization | Behavior |
| --- | --- | --- |
| GET `/api/auth/config` | Public | Client ID + browser-bound sign-in challenge |
| POST `/api/auth/google` | Same-origin + signed Google ID token/challenge | Exact allowed account; seven-day session |
| POST `/api/auth/logout` | Same-origin | Clears website session |
| `/api/live/session` | None | Retired; returns 410 |
| GET `/api/live/status` | Viewer cookie or bridge bearer | Budget and activation state |
| GET `/api/live/events` | Viewer cookie | Up to five event records/reports |
| GET/HEAD `/api/live/events/:id/video` | Viewer cookie | Original MP4, supports one byte range |
| GET/HEAD `/api/live/events/:id/frames` | Viewer cookie | JPEG contact sheet |
| DELETE `/api/live/events/:id` | Same-origin + viewer cookie | Delete stored clip, frames, event, and cached master; preserve processing budget |
| PATCH `/api/live/events/:id/report` | Same-origin + viewer cookie | Edit saved summary with expected-current-text check; preserve original/provenance and clear master |
| GET `/api/live/master` | Viewer cookie | Current source coverage and cached report; no inference |
| POST `/api/live/master` | Same-origin + viewer cookie | Generate/cache a bounded synthesis of up to five event reports |
| POST `/api/live/ingest` | Bridge bearer + enabled flag | Bounded multipart metadata/video/frames |

Report states: `pending`, `ready`, `failed`, `not_configured`. An interrupted provider call may leave an event pending; inspect it manually rather than automatically retrying. A failed structured-output check does not substitute invented report text.

## Validation record

- Seventeen automated Worker tests pass: existing routes, private access, credential separation, concurrent five-event cap, content deduplication, ranged video retrieval, provider-failure behavior, evidence validation, saved prose recovery without another AI call, deletion authorization/cleanup/dedup, deletion during inference, master source selection/cache/concurrency, master failure/call limit, deletion during master generation, repetition/truncation cleanup without new inference, and editorial revision authorization, original/provenance preservation, stale/invalid edits, deletion protection, and zero-inference editing.
- Production has five concise, editorially revised event summaries, with original prose preserved and edits labeled. Three exploratory model rewrite calls produced filler; the final saved edits use only actions in the original text and require no inference. The regenerated master uses Workers AI over all five revised summaries. Three master calls have been used in total, leaving seven; its repetitive tail is normalized to four sentences without another call. Source coverage remains five of five, and all clips remain intact.
- Local isolated SQLite integration verified deletion removes the record and cached master while preserving the lifetime budget. Browser checks verified master generation with an explicitly labeled mock, source links, deletion-dialog cancellation, and the empty state after an API deletion. Real production clips were not deleted.
- Three bridge tests pass: sender/subject/timezone parsing, strictly read-only IMAP command use, and refusal to redirect credentials.
- Real received 24.9-second MP4: six frames extracted successfully (0, 2.025, 3.925, 5.925, 7.925, 9.825 seconds); original stored/retrieved byte-for-byte through the local SQLite Durable Object. Byte-range response matched source bytes.
- Local browser verified valid/invalid sign-in, session persistence, sign-out, real clip playback, and sampled-image display. The supported browser-tool smoke check also verified the original demo login, all four reports, master timeline, library filters/empty state, and sign-out; the CDP harness was not run because this computer-use session requires the supported browser tool. AI was deliberately disabled in this test; the page accurately displays that no AI report was generated.
- Cloudflare deployment dry-run and branch preview build pass. Production secrets, approved model terms, private sign-in, and actual model inference are verified. All four originals were retrieved byte-for-byte by digest; an authenticated range request returned the correct 1,024 bytes. Production browser playback reached ready state 4 and advanced through the 24.9-second clip. A downloaded text report matched the displayed event summary and evidence limitations.
- The first inference returned prose instead of the requested JSON. Its saved summary was recovered without another inference call; its unreliable frame-by-frame claims were discarded. Later prompts request a short paragraph with a 200-token output ceiling (the first request used 600). Three Gmail imports returned ready reports with this prompt. These are real model outputs, still unreviewed and not a visual-accuracy benchmark.
- Keychain credential retrieval and read-only Gmail ingestion succeeded. The subsequent polling cycle collected the fifth event and exited at the cap. When the cap is reached the bridge exits, and additional clips are not uploaded. Existing reports remain available.

Run `npm run test:auth`, `npm run test:camera`, `npm run test:bridge`, syntax checks, the existing demo smoke test (or supported browser-tool equivalent), and `npm exec wrangler deploy -- --dry-run`. Local Wrangler AI bindings can call the real service even in local mode; keep `CAMERA_AI_ENABLED=false` unless explicitly running a real inference test.

References: [Workers AI model](https://developers.cloudflare.com/workers-ai/models/llama-3.2-11b-vision-instruct/), [free AI allocation](https://developers.cloudflare.com/workers-ai/platform/pricing/), [Durable Object limits](https://developers.cloudflare.com/durable-objects/platform/limits/).
