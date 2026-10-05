# ParcelSentinel

Package lockbox that (1) physically secures a delivered package and (2) keeps a classified,
timestamped record of what happened around it. Core idea: **temporal reasoning**, meaning we classify an
event from the ORDER of things that happened (sensors + PIN + what the camera saw), not from one frame.

## Existing repo + deployment (read first)
- The repo is a **Cloudflare Workers** project: `wrangler.jsonc` (main `src/index.js`, static assets from
  `public/` via the `ASSETS` binding, `run_worker_first: ["/api/*"]`), `package.json` scripts
  `dev` (wrangler dev) and `deploy` (wrangler deploy).
- **CI/CD is Cloudflare Workers Builds:** pushes to the repo build and deploy through Cloudflare's Git
  integration. `.github/workflows/ci.yml` only runs lint + tests (never deploys). Pushing to `main` = production deploy.
  Work on branches and open PRs. Never push to main.
- Keep the Worker name, `main`, and assets setup in `wrangler.jsonc` unchanged unless a change is required
  (e.g., adding D1/R2 bindings), and explain any change in the PR. `npm run deploy` must keep working.
- Secrets are Worker secrets (`wrangler secret put ...`), with `.dev.vars` for local dev (already gitignored).
  The existing `TEST_SECRET` + `/api/secret-check` route was a deployment test, so it may be replaced.
- Note: `.gitignore` has `.env*`, which also ignores `.env.example`. Add `!.env.example` (and
  `!.dev.vars.example`) so the example files can be committed.
- Anything in `public/` is publicly served. Never put secrets or event data there.
- Adding a GitHub Actions workflow that only runs lint + tests (no deploy) is fine. It must not deploy
  or interfere with Cloudflare's builds.

## Cloudflare access
- The cloud environment may have a Cloudflare API token attached by the platform (hidden from you) plus
  `CLOUDFLARE_ACCOUNT_ID`. Check with `npx wrangler whoami`. If that fails, don't try other login methods.
  Write the config/migrations and list the exact commands for a human to run.
- If wrangler is authenticated: you MAY create the D1 database (`parcelsentinel-db`) and R2 bucket
  (`parcelsentinel-media`), add their bindings to `wrangler.jsonc`, and apply migrations to the REMOTE dev
  database, but ASK in chat before each of these the first time.
- NEVER run `wrangler deploy`, never delete Cloudflare resources, and never change secrets without asking.
  Production deploys happen only through Cloudflare's Git integration when a human merges to main.
- Worker secrets for real values (device token, email API key) are set by a human with `wrangler secret put`.
  Never commit or echo them.

## Non-negotiable design rules
1. **The lock path is local and deterministic.** Only a valid PIN on the keypad (or the delivery key
   when the box is empty) releases the latch. The vision model, the cloud, and the dashboard have
   NO code path to the latch. Enforce this structurally: the latch driver is only importable by
   the access-control module.
2. **Fail secure.** Loss of Internet or power never unlocks the box. The latch is fail-secure and
   relocks mechanically when the lid closes, so software never has to command a relock.
3. **Sensors are authoritative for physical facts.** If the model says `remove_package` but the
   package sensor still reads present, the package is present. Log the disagreement.
4. **The model describes actions. It never judges people.** It never decides "thief." The
   "potentially suspicious" label comes from the state layer when the order breaks the secure flow.
5. **Works offline.** Keypad, latch, sensors, and local log keep working with no network. Events
   queue locally and upload in order when the network returns.
6. **Everything runs in sim mode.** Every hardware piece has a sim backend so the whole system
   runs and is tested on a laptop or in CI with no hardware.

## Hardware (VERIFY ON ARRIVAL items must be config values, not constants)
- **Edge controller:** Raspberry Pi 4 (Raspberry Pi OS 64-bit, Python 3.11+).
- **Sensors on GPIO:** IR break-beam (package present), magnetic reed switch (lid open/closed),
  PIR (motion), 3x4 matrix keypad. Use gpiozero, with its MockFactory pin factory in sim/tests.
  Pin numbers come from config.
- **Latch:** 12 V fail-secure solenoid driven through a MOSFET board from one GPIO pin.
  Unlock = timed pulse (default 5 s, max 10 s, configurable). Default pin state low.
- **Camera: Reolink Lumus Pro** (replaces the Pi Camera Module 3 in the original proposal).
  This is a Wi-Fi network camera, NOT a CSI camera. Picamera2 does not apply.
  - Published specs: 3840x2160 max at up to 20 fps (default 15), H.265, horizontal FOV 106°,
    vertical 56°, IR night vision, 2.4/5 GHz Wi-Fi 6, WPA/WPA2/WPA3, NO Ethernet port, 5 V 1 A DC power,
    on-camera person/vehicle/animal detection (no package detection), microSD up to 512 GB.
  - Protocols listed: RTSP, RTMP, ONVIF, HTTP/HTTPS, FTP, SMTP, NTP.
  - Main stream for evidence clips, sub stream for continuous buffering and frame sampling.
  - RTSP URL pattern used by Reolink cameras (VERIFY ON ARRIVAL, keep in config):
    `rtsp://USER:PASS@CAM_IP:554/h264Preview_01_sub` and `.../h264Preview_01_main`.
    Main may need the `h265Preview_01_main` path. RTSP and ONVIF may need to be switched on in the
    Reolink app (Settings > Network > Advanced). Port and paths are config values.
  - Optional: Reolink's HTTP API (`/cgi-bin/api.cgi`) offers a JPEG snapshot and motion/AI state.
    Treat it as optional and VERIFY ON ARRIVAL. RTSP is the primary path.
  - The camera's own person detection may serve as an EXTRA trigger, never as a replacement
    for the Pi's sensors.
  - Credentials live in `.env` only, never committed.

## Pipeline
1. **Trigger:** PIR, lid change, package-state change, or (optional) camera person/motion event.
2. **Capture:** The edge service keeps a rolling buffer of the camera SUB stream (ffmpeg segment
   muxer or PyAV, a few seconds of pre-roll). On trigger, save pre-roll + post-trigger as one clip.
   End early when motion stops and the lid is closed. Cap the clip length. Record the main stream too
   if bandwidth allows (config flag). Handle RTSP drops with reconnect + backoff and log gaps.
3. **Frame sampling:** Extract N evenly spaced, timestamped frames per clip (N in config), downscaled.
4. **Vision:** Send frames + before/after sensor state + a fixed prompt to a hosted multimodal model.
   Keep the provider behind an interface (Anthropic Claude as the default implementation, a stub for tests).
   Allowed action labels ONLY:
   `approach, carry_package, place_package, remove_package, open_lid, pull_or_pry_lid, touch_box, leave, none`.
   The response must be JSON: list of {label, frame_index}. Validate with a schema. Retry once on failure,
   then mark observations unavailable and classify from sensors alone.
5. **Temporal state layer:** Merge the timestamped state log + PIN results + model actions into one
   ordered timeline. Classify into exactly one of:
   - `delivery`: box empty → delivery key → lid open → package present → lid closed
   - `authorized_retrieval`: package present → valid PIN → latch released → lid open → package absent → lid closed
   - `potentially_suspicious`: package present and no valid PIN in the event, plus any of: failed PIN,
     lid movement without release, package gone without valid PIN, or model reports `pull_or_pry_lid`
   - `no_relevant_event`: trigger with no package, lid, or PIN change
   Same actions in a different order can yield a different class, and the tests must prove that.
   Keep the rules in one readable module with a trace explaining WHY each class was chosen.
6. **Notify + store:** Email the resident for `delivery` and `potentially_suspicious`. Retrievals and
   no-event records appear on the dashboard only.

## Access control
- Delivery key (`#`) works only when the box reads empty: releases the latch for the pulse duration, no code.
- Resident PIN: 4–6 digits + confirm. Store a salted hash (argon2 or bcrypt). Never store or log plaintext.
- 5 consecutive failures → 60 s keypad lockout (configurable). Log every attempt (no digits) to the state log.

## Local state + interfaces
- Local SQLite is the source of truth for physical state: package, lid, latch, last PIN result, event active.
  Every change is timestamped.
- One JSON event record crosses from edge to cloud:
  `event_id, t_start, t_end, trigger, state_log[], observations[], event_class, classification_trace, media_keys[]`.
  Define it once as a JSON Schema file in `shared/`, used by the Python edge (pydantic model generated
  from or validated against it) and by the JS Worker. Add a test that both sides accept the same sample records.
- Upload queue: persistent and ordered, retries with backoff, survives reboot.

## Backend + dashboard
- The backend is the **existing Cloudflare Worker** (JavaScript, `src/`). Do not add a separate server.
  Use Cloudflare bindings: **D1** for event records and users, **R2** for clips and frames.
  Keep data access in small modules so storage could be swapped later.
- API routes under `/api/*`: event ingest from the Pi (authenticated with a per-device token stored as a
  Worker secret), event list/detail, presigned or Worker-proxied media with short expiry, login/logout.
- Resident login required before ANY event data or media is returned (session cookie, password hashed
  with Web Crypto PBKDF2). Media links expire.
- Dashboard: static files in `public/` (plain HTML/CSS/JS like what's there now, no heavy framework) calling
  `/api/*`. Event list (time, class, sensor summary, thumbnail), event detail with clip playback, frame strip,
  and the classification trace.
- Email via a pluggable notifier in the Worker (e.g., Cloudflare Email sending or an HTTP email API, behind
  one function). Console/log notifier in local dev and tests.
- The vision model call happens on the Pi (edge), not in the Worker, so the Pi can classify from sensors
  alone when offline. The Worker only stores and displays results.
- Local dev: `wrangler dev` with local D1/R2. Provide a migrations folder for D1 and a seed script.
- Worker tests: vitest with `@cloudflare/vitest-pool-workers` (or plain vitest + mocks), runnable with `npm test`.

## Simulation + tests (required)
- `SIM=1` runs the entire system with mock GPIO, a fake camera that replays `tests/fixtures/*.mp4`
  (generate simple synthetic clips if none exist), and a stub vision provider returning scripted actions.
- Scenario tests (each with the expected label written in the test BEFORE running):
  1. normal delivery  2. authorized retrieval  3. pass-by (no event)
  4. unauthorized attempt (failed PINs + pry, latch never released)
  5. reordered sequence (same actions, different order → different/correct class)
  6. internet disconnect (latch stays locked, PIN retrieval still works, queue drains on reconnect)
- A test asserting that no module outside access control imports the latch driver.
- Everything runs with no hardware, no camera, no real model calls, and no secrets:
  `pytest` for the edge, `npm test` for the Worker. The Cloudflare build must still succeed.

## Repo layout (keep the existing Cloudflare files where they are)
src/            Cloudflare Worker backend (existing index.js plus routes, auth, storage, notify)
public/         dashboard (existing static site, extended)
migrations/     D1 schema migrations
edge/           Raspberry Pi service in Python (access, sensors, camera, capture, vision, state, queue, main)
shared/         event JSON Schema + sample records
tests/          Python unit + scenario tests, fixtures/ (Worker tests can live in test/ or src/__tests__)
docs/           ARCHITECTURE.md, BRINGUP.md
deploy/         systemd unit for the Pi, .env.example

## Team ownership (for code organization and PR reviewers)
- Stephen Abkin (lead): vision + multimodal pipeline (capture, frames, prompt/schema, vision validation)
- Shivam Aggarwal: temporal state logic + backend/dashboard
- Xander Bauer: access-control electronics (keypad, latch driver, lockout)
- Sullivan Irons-Camp: integration + architecture (event record, upload queue, integration tests)
- Lucus Kim: edge controller + sensing (Pi setup, PIR, reed, break-beam)
- Navdha Koladia: enclosure + hardware validation
Every PR needs one reviewer other than the author.

## Conventions
- Edge: Python 3.11+, type hints. Worker: modern JavaScript (ES modules, matching the existing code).
  Small modules, light comments. Prefer clear, plain code over clever code.
- Edge config via a YAML file + `.env` for secrets. Commit `.env.example`, never `.env`.
- No secrets, camera passwords, PINs, or real email addresses in the repo or logs.
