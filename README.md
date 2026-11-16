# ParcelSentinel

Texas A&M CSCE 483 capstone · Team GateKeepers

A resident dashboard prototype demonstrating package status, individual video-event reports, and a master report that connects evidence across time. Hosted by the existing Cloudflare Worker setup.

Website: [parcelsentinel.stephen122204.workers.dev](https://parcelsentinel.stephen122204.workers.dev/)

## Camera event pilot

Open [ParcelSentinel](https://parcelsentinel.stephen122204.workers.dev/) and continue with Google using **csce483gate@gmail.com**. The main dashboard includes saved clips, event reports, and a master report. Other accounts are rejected by the server. No website password is shown or stored; the former demo and workspace-key logins are retired. See [Google sign-in setup](docs/GOOGLE_SIGNIN.md).

The archive keeps clips until you delete them, with 900 MB reserved for media and metadata within the existing free database. Each full MP4 can be up to 8 MiB; analysis samples up to six frames from its first ten seconds. There is no lifetime clip-count limit. The Master report combines only the latest five retained events. Deleting a website clip frees storage and leaves Gmail/Mac copies untouched; deleted clips are not re-imported.

A local read-only Gmail bridge delivers attachments while running. Daily AI allowances are separate: 100 event-report attempts and ten master-report attempts per UTC day. Excess clips still save with queued reports. Imports pause if storage fills; existing clips are never automatically evicted. Reports are visual interpretations, not lock/access decisions.

See [camera setup and validation](docs/CAMERA_PILOT.md) for bridge operation and current deployment status. Local development and branch previews keep ingestion and AI disabled. No paid plan has been added.

## Run locally

To connect the Pi's event journal to the website, follow
[Device uploads](docs/DEVICE_UPLOADS.md). This adds read-only hardware activity
to Overview; the local controller remains responsible for lock operation.

For the staged hardware-to-website integration work, see
[the integration plan](docs/INTEGRATION_PLAN.md). Run `npm run test:integration`
for an offline software baseline; hardware acceptance is tracked separately.

For local hardware lock control, connect the ESP32 running the project's
`architecture/parcelsentinel/parcelsentinel/firmware/esp32` firmware by USB.
Stop the `parcelsentinel` controller service first if it is running; the tool
needs sole use of the serial port. From this repository's root:

```sh
python -m pip install pyserial
python scripts/lock_control.py --port /dev/ttyUSB0 lock
python scripts/lock_control.py --port /dev/ttyUSB0 unlock --seconds 5
```

On Windows, replace `/dev/ttyUSB0` with the ESP32's port, such as `COM3`.
Without `--port`, the tool uses `PARCELSENTINEL_SERIAL`, then `/dev/ttyUSB0`.
Unlock automatically relocks after the granted duration, capped by the
existing HAL and firmware. Success reports the controller's acknowledgement,
not independent proof that the mechanical latch moved. Restart the controller
service after testing. To simulate without hardware or dependencies:

```sh
python scripts/lock_control.py --mock lock
python scripts/lock_control.py --mock unlock --seconds 1
```

This is a trusted local operator tool; see the
[controller guide](architecture/parcelsentinel/parcelsentinel/README.md#local-lock-control).

Requires a current Node.js installation.

```sh
npm install
npm run dev
```

Open the local URL printed by Wrangler (usually `http://localhost:8787`). Configure a separate local Google test client and session secret as described in `docs/GOOGLE_SIGNIN.md`. Authentication fails closed when unconfigured.

## Professor demo walkthrough

1. Sign in with the project Google account, open `/demo/` directly (its dashboard link is temporarily hidden), and show the fictional box state: locked, lid closed, package collected.
2. Open one of the four sample clips. Play or scrub its illustrated sequence and click the ordered evidence to see the sample sensors change.
3. Review the event's report, observations, and access record.
4. Open **Master report** to follow delivery → passerby → denied access → authorized pickup. Evidence links open the corresponding event report.
5. Use **Video library** to search or filter the four events. Reports can be downloaded as text, and the master report can be printed.

All activity in the walkthrough at `/demo/` is fictional sample data dated October 12, 2026. Clips are illustrated simulations and reports are handwritten examples. It shares the main site's server-verified Google session. Real reports and videos live on the main dashboard; the real view does not claim connected sensor or lock state.

## Files and integration boundaries

- `public/demo-data.js`: sample status, event types, ordered sensor evidence, and report content.
- `public/index.html` and `public/live/`: Google sign-in and the real camera dashboard, library, and master report.
- `src/auth.js`: Google token verification, exact account restriction, signed sessions, and logout.
- `public/app.js`: the protected fictional walkthrough and simulated clip playback.
- `public/styles.css`: responsive light/green design and print layout. Google Fonts are optional; local sans-serif fallbacks work without network access.
- `src/index.js`: existing Worker API and static asset fallback. `/api/secret-check` checks configuration without returning a secret value.
- `wrangler.jsonc`: existing Cloudflare Worker and asset configuration.
- `docs/PROTOTYPE_DESIGN.md`: implementation decisions, data contract, visual direction, limitations, and future integration roadmap.

No frontend build is needed. The integrated camera pilot provides bounded private media, Google authentication, and model inference. Device records and outgoing report notifications remain unconnected. Physical lock authority must remain local and deterministic.

## Future environment variables and secrets

A gitignored `.env` has been created locally with empty future placeholders. On a new checkout, copy `.env.example` to `.env`. Google sign-in needs `GOOGLE_CLIENT_ID` and a random `SESSION_SECRET`; ingestion needs `CAMERA_INGEST_KEY`. Other placeholders remain reserved.

Wrangler supports local `.env` files. If `.dev.vars` exists, it takes precedence and `.env` is not loaded; choose one format. `.dev.vars.example` is supplied as an alternative. See [Cloudflare's local environment guide](https://developers.cloudflare.com/workers/local-development/environment-variables/).

For the deployed backend, add the actual values in **Cloudflare dashboard → Workers & Pages → ParcelSentinel → Settings → Variables and Secrets → Add**, choosing **Secret** for keys and tokens. Match the variable names expected by the backend. The local `.env` is not automatically uploaded or used by production. See [Cloudflare's secrets guide](https://developers.cloudflare.com/workers/configuration/secrets/).

## Deployment

The existing automatic deployment from GitHub `main` remains in place. For an authorized manual deployment, use `npm run deploy`. Runtime secrets stay in Cloudflare or uncommitted local environment files.
