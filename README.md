# ParcelSentinel

CSCE 483 senior capstone, Team GateKeepers. A package lockbox that physically secures a delivery and
keeps a classified, timestamped record of what happened around it. The event class comes from the
**order** of sensor changes, keypad results and camera observations, not from a single frame.

See [`CLAUDE.md`](CLAUDE.md) for the design rules and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
for how the pieces fit. [`docs/BRINGUP.md`](docs/BRINGUP.md) is the checklist for the day the hardware arrives.

| Part | Where | Runs on |
|---|---|---|
| Edge service (sensors, keypad, latch, camera capture, vision, classifier, upload queue) | `edge/` | Raspberry Pi 4, or any laptop with `SIM=1` |
| Backend API (event ingest, auth, media) | `src/` | Cloudflare Worker (D1 + R2) |
| Resident dashboard | `public/` | Static assets served by the same Worker |
| Event record JSON Schema + samples | `shared/` | Used by both sides |
| D1 migrations | `migrations/` | Cloudflare D1 |

## Quick start (no hardware needed)

Requirements: Python 3.11+, Node 20+, ffmpeg on `PATH`.

```bash
python3 -m venv .venv && . .venv/bin/activate
make install          # pip install -e ".[dev]" + npm install
make test             # pytest (edge) + vitest (worker)
make sim              # runs the six scenarios end to end and prints the classified events
```

`make sim` uses mock GPIO (gpiozero `MockFactory`), a fake camera that replays `tests/fixtures/*.mp4`,
a stub vision model with scripted actions, and an in-process fake of the Worker API.

## Edge service

Configuration lives in [`config/edge.yaml`](config/edge.yaml) (committed defaults, no secrets). Secrets go in
`.env` at the repo root, copied from [`deploy/.env.example`](deploy/.env.example). Values marked
**VERIFY ON ARRIVAL** (GPIO polarity, RTSP paths, keypad layout and so on) are config, not code.

```bash
SIM=1 python -m edge.main            # run the live service loop in sim mode (Ctrl+C to stop)
python -m edge.tools.set_pin         # set the resident PIN (stores an argon2 hash, never the digits)
python -m edge.tools.hwcheck --help  # bring-up checks: sensors, keypad, camera, clip, vision, upload
python -m edge.main                  # on the Pi, real hardware (normally run by systemd)
```

On the Pi, `deploy/parcelsentinel-edge.service` runs the service under systemd. The full procedure is in
`docs/BRINGUP.md`.

## Worker + dashboard

```bash
cp .dev.vars.example .dev.vars                 # local-only secrets for wrangler dev
npm run db:migrate:local                       # apply D1 migrations to the local D1
npm run db:seed:local -- --email you@example.com   # create a resident login (prompts for password)
npm run dev                                    # http://localhost:8787
```

Full local demo: with `npm run dev` running, push the six simulated scenarios (records, clips and frames)
into the local Worker and browse them in the dashboard:

```bash
python -m edge.sim --upload http://localhost:8787 --token dev-device-token
```

`npm run dev` uses the `local` wrangler environment, which carries placeholder D1/R2 bindings so local
dev works before the real Cloudflare resources exist. `npm test` runs the Worker tests in the Workers runtime
via `@cloudflare/vitest-pool-workers`.

### Cloudflare setup (one-time, done by a human)

Production deploys happen only through Cloudflare Workers Builds when a PR is merged to `main`.
Until the D1/R2 bindings below exist, the deployed Worker serves the dashboard and answers
`/api/*` with `503 storage_not_configured` (it never crashes the deploy).

```bash
npx wrangler login
npx wrangler d1 create parcelsentinel-db          # copy the database_id it prints
npx wrangler r2 bucket create parcelsentinel-media
# add the d1_databases / r2_buckets blocks shown (commented) in wrangler.jsonc, with the real database_id
npx wrangler d1 migrations apply parcelsentinel-db --remote
npx wrangler secret put DEVICE_TOKEN               # same value as DEVICE_TOKEN in the Pi's .env
npx wrangler secret put MEDIA_SIGNING_KEY          # long random string
npx wrangler secret put RESEND_API_KEY             # optional, only if NOTIFIER=resend
node scripts/seed.mjs --email you@example.com --remote   # create the resident login in the remote D1
```

## Repository layout

```
src/            Cloudflare Worker backend (routes, auth, storage, notify)
public/         resident dashboard (plain HTML/CSS/JS)
migrations/     D1 schema migrations
edge/           Raspberry Pi service (access, hal, capture, vision, state, uplink, sim)
shared/         event JSON Schema + sample records
tests/          Python unit + scenario tests, fixtures/
test/           Worker tests (vitest)
docs/           ARCHITECTURE.md, BRINGUP.md
deploy/         systemd unit, .env.example
config/         edge.yaml
```

## Team

Stephen Abkin (lead, vision pipeline), Shivam Aggarwal (state logic, backend/dashboard), Xander Bauer
(access-control electronics), Sullivan Irons-Camp (integration, event record, upload queue), Lucus Kim
(edge controller + sensing), Navdha Koladia (enclosure + hardware validation). Every PR needs one reviewer
other than the author.
