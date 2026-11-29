# ParcelSentinel

Texas A&M CSCE 483 capstone · Team GateKeepers

ParcelSentinel is a lockable package cabinet with a resident website. A Raspberry
Pi 5 and an ESP32 run the keypad, latch, load cells, reed switch and door winch.
The website shows camera clips with an AI summary for each event, a master report
across the latest five events, and whether a package is in the cabinet.

Website: [parcelsentinel.stephen122204.workers.dev](https://parcelsentinel.stephen122204.workers.dev/)

## What runs where

| Part | Location | Role |
| --- | --- | --- |
| Cloudflare Worker | `src/`, `public/`, `wrangler.jsonc` | Google sign-in, private clip storage, event and master reports, Cabinet status |
| Camera bridge | `scripts/camera_bridge.py` (Mac) | Reads Reolink person-alert emails from Gmail (read-only) and uploads each clip with sampled frames |
| Pi controller | `architecture/parcelsentinel/parcelsentinel/` | PIN checks, latch safety, tamper alarm, automatic door close, local event journal |
| ESP32 firmware | `architecture/parcelsentinel/parcelsentinel/firmware/esp32/` | All physical I/O and the firmware safety rules |
| Device uploader | `scripts/device_uploader.py` (Pi) | Sends the controller's event journal to the website |

Physical lock authority stays with the Pi controller and the ESP32. The website,
the camera bridge and the model never command the latch or the winch.

## Website

Sign in with Google using **csce483gate@gmail.com**. The server rejects every
other account. See [Google sign-in](docs/GOOGLE_SIGNIN.md).

- **Overview and Video library** list saved clips. Each clip has an event summary
  written by Llama 3.2 11B Vision on Cloudflare Workers AI from up to six frames
  sampled in the first 30 seconds.
- **Master report** summarizes the latest five saved events and flags possible
  tampering.
- **Cabinet** shows **Package there** or **Package not there** from the latest
  load reading or package event sent by the Pi.
- The authenticated device API exposes recent telemetry from the Pi's event journal.
- `/demo/` is a fictional walkthrough with illustrated clips and handwritten
  reports. It uses the same Google session. See
  [the demo walkthrough](docs/PROTOTYPE_DESIGN.md).

Clips stay until you delete them. The archive reserves 900 MB for media and
metadata, and each MP4 can be up to 8 MiB. The website allows 100 event reports
and ten master reports per UTC day. Clips that arrive after the allowance is used
stay queued for analysis. Deleting a clip frees its storage and prevents it from
being imported again.

## Camera bridge

The bridge runs on a Mac and checks Gmail about every five seconds in watch mode:

```sh
python3 -m venv .venv
.venv/bin/pip install -r scripts/camera-requirements.txt
.venv/bin/python -u scripts/camera_bridge.py --use-keychain --watch
```

See [the camera guide](docs/CAMERA_PILOT.md) for credentials, report rules and
reanalysis.

## Pi controller and Cabinet telemetry

Install, bring-up, PIN management and the latch safety invariants are in the
[controller guide](architecture/parcelsentinel/parcelsentinel/README.md), along
with [local lock control](architecture/parcelsentinel/parcelsentinel/README.md#local-lock-control).
See the [ESP32 pin map](architecture/parcelsentinel/parcelsentinel/firmware/esp32/README.md#pin-map)
and [door winch guide](architecture/parcelsentinel/parcelsentinel/DOOR_WINCH.md)
for wiring. Follow [Device uploads](docs/DEVICE_UPLOADS.md) to send the Pi's
event journal to the website.

## Run the website locally

Requires a current Node.js installation.

```sh
npm install
npm run dev
```

Open the URL printed by Wrangler (usually `http://localhost:8787`). `npm run dev`
keeps camera ingestion and AI disabled. Sign-in needs a separate local Google
test client and session secret, as described in
[Google sign-in](docs/GOOGLE_SIGNIN.md). Without them, authentication fails closed.

## Tests

```sh
npm run test:auth          # Google token and session checks
npm run test:camera        # camera archive, reports and media
npm run test:device        # device uploads and Cabinet status
npm run test:bridge        # camera bridge and device uploader (Python)
npm run test:demo          # browser smoke test of /demo/ (needs Chrome or Edge)
npm run test:integration   # all website, bridge, controller and firmware-simulator suites
```

The controller suite also runs on its own with
`python -m pytest -q architecture/parcelsentinel/parcelsentinel/tests`. Its
firmware simulator tests need `g++`. `npm run test:integration` writes logs and a
summary to the ignored `.wrangler/integration/` folder. These tests use
fixtures only and do not exercise real hardware or production.

## Configuration

Copy `.env.example` to `.env` (or `.dev.vars.example` to `.dev.vars`) for local
development. Wrangler ignores `.env` when `.dev.vars` exists, so use one.

| Name | Used for |
| --- | --- |
| `GOOGLE_CLIENT_ID` | Google sign-in client (public identifier) |
| `SESSION_SECRET` | Signs website sessions, at least 32 characters |
| `CAMERA_INGEST_KEY` | Camera bridge uploads, at least 32 characters |
| `DEVICE_INGEST_KEY` | Pi device uploads, at least 32 characters |
| `TEST_SECRET` | Optional, reported only as configured or not by `/api/secret-check` |

`CAMERA_INGEST_ENABLED` and `CAMERA_AI_ENABLED` are set in `wrangler.jsonc`.
Branch previews keep both off. For production, add secrets in **Cloudflare
dashboard → Workers & Pages → ParcelSentinel → Settings → Variables and
Secrets**, choosing **Secret**. Local files are never uploaded. See Cloudflare's
guides to [local variables](https://developers.cloudflare.com/workers/local-development/environment-variables/)
and [secrets](https://developers.cloudflare.com/workers/configuration/secrets/).

## Deployment

Pushes to GitHub `main` deploy automatically through Cloudflare. For a manual
deployment, run `npm run deploy`.

## Repository layout

- `src/index.js`: Worker entry, routing and the static-asset fallback.
- `src/auth.js`: Google token verification, the single-account allowlist and signed sessions.
- `src/camera.js`: camera archive Durable Object, report prompts and checks, master report.
- `src/device.js`: device upload validation and Cabinet status storage.
- `src/http.js`: bounded request reading and constant-time secret comparison.
- `public/index.html`, `public/live/`: sign-in page and the camera dashboard.
- `public/demo/`, `public/app.js`, `public/demo-data.js`, `public/styles.css`: the fictional walkthrough.
- `scripts/`: camera bridge, device uploader and test runners.
- `tests/`: website and bridge tests.
- `architecture/parcelsentinel/parcelsentinel/`: Pi controller, ESP32 firmware and their tests.
