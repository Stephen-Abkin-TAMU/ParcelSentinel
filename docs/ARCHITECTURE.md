# Architecture

```
            ┌──────────────────────── Raspberry Pi 4 (edge/) ─────────────────────────┐
 keypad ───►│ access/  ── only path to ──► access/_latch.py ──► GPIO23 ──► MOSFET ──► solenoid
            │   ▲ delivery key needs "box empty" from the debounced package sensor     │
 beam  ────►│ hal/sensors ─► SensorPoller ─┐                                            │
 reed  ────►│                              ├─► state log (SQLite) ─► EventTracker       │
 PIR   ────►│                              │                          │ event ended   │
            │ hal/camera (RTSP sub stream) ─► capture/buffer (rolling segments)         │
            │                                     │                   ▼               │
            │                         capture/clip + frames ─► vision/ (Claude, stub)    │
            │                                                         │ actions       │
            │                                   state/classifier ◄────┘ (ordered)     │
            │                                         │ class + trace                 │
            │                         uplink/queue (SQLite, ordered) ─► uplink/client │
            └─────────────────────────────────────────────┼──────────────────────────┘
                                                          │ HTTPS, Bearer DEVICE_TOKEN
            ┌──────────────── Cloudflare Worker (src/) ───▼──────────────────────────┐
            │ /api/device/media  → R2      /api/device/events → schema check → D1    │
            │ notify.js (delivery, potentially_suspicious) → email                    │
            │ /api/auth/*  /api/events  /api/media (login + signed, expiring links)   │
            │ public/ dashboard (static, no data inside)                              │
            └─────────────────────────────────────────────────────────────────────────┘
```

There is no arrow from the vision model, the queue, or the Worker to the latch. That is the
first design rule, and `tests/test_latch_isolation.py` fails the build if anything outside
`edge/access/` imports the latch driver.

## Edge modules (`edge/`)

| Module | Job | Owner |
|---|---|---|
| `config.py` | YAML config + `.env` secrets; `SIM=1` forces sim backends | Sullivan |
| `hal/sensors.py` | break-beam, reed, PIR via gpiozero; polarity from config; debounce | Lucus |
| `hal/camera.py` | Reolink RTSP URLs, optional HTTP API + person trigger, file-replay sim camera | Stephen |
| `access/` | keypad, PIN hash, lockout, delivery key, **private latch driver** | Xander |
| `state/` | SQLite state store, event lifecycle tracker, **classifier** | Shivam |
| `capture/` | rolling segment buffer, clip assembly, frame sampling | Stephen |
| `vision/` | prompt, response schema, provider interface (Claude / stub), retry-once client | Stephen |
| `pipeline.py` | event finalizer: clip → frames → vision → classify → record → queue | Sullivan |
| `uplink/` | event record model, persistent ordered queue, Worker client | Sullivan |
| `service.py`, `main.py` | main loop and process wiring | Sullivan |
| `sim/` | fixtures, scenario scripts, fake Worker, runner (`make sim`) | Sullivan |
| `tools/` | `set_pin`, `hwcheck` bring-up checks | all |

### Threads on the Pi

- **Main loop** (every 20 ms): read sensors, scan keypad, run access control, end latch pulses, track
  events. Never touches the network or ffmpeg, so the keypad and latch stay responsive offline.
- **Recorder** (one per stream): supervises the ffmpeg segment process, reconnects with backoff, logs gaps.
- **Finalizer** (one worker): builds each finished event. One at a time keeps queue order = event order.
- **Uploader**: drains the queue head-first with backoff.

### Event lifecycle

`IDLE → ACTIVE` on a trigger (motion, lid, package, keypad, optional camera person). The physical
state just before the trigger is the event's initial state. `ACTIVE → ended` when nothing has
happened for `event.idle_end_s` **and** the lid is closed, motion is idle and the latch is engaged,
or at `event.max_event_s`.

### Classification (`edge/state/classifier.py`)

One module, first match wins, every decision explained in the trace:

1. `potentially_suspicious` when the secure flow breaks while the package is present: lid opened
   without a release, package gone before any valid PIN, the model saw `pull_or_pry_lid` while the
   latch was engaged and no valid PIN had been entered, or failed PINs with no valid PIN in the event.
   Extension (team decision to review): forcing the lid of an empty box is also flagged.
2. `delivery`: empty → delivery key → lid open → package present → lid closed.
3. `authorized_retrieval`: present → valid PIN → latch released → lid open → package absent → lid closed.
4. `no_relevant_event`: no package, lid, or PIN change.
5. Fallbacks: a delivery/retrieval that got as far as the package change but left the lid open keeps
   its class with an "incomplete" note; anything else without a violation is `no_relevant_event`.

Sensors win over the model: a `remove_package` the beam contradicts is logged as a disagreement and ignored.
A typo followed by the correct PIN is a retrieval, not an attack. The model's `pull_or_pry_lid`
after a legitimate release (someone lifting a stiff lid) does not count.

## Event record (`shared/event.schema.json`)

The single contract between edge and cloud: `event_id, t_start, t_end, trigger, state_log[],
observations[], event_class, classification_trace, media_keys[]` plus `schema_version`, and optional
`device_id`, `initial_state`, `final_state`, `vision`, `ended_by`. Python validates with `jsonschema` and a
pydantic model; the Worker validates with `@cfworker/json-schema`. Both test suites run the same samples
in `shared/samples/`, including one record produced by the edge simulator.

The vision response has its own, smaller contract: `{"actions": [{"label", "frame_index"}]}` with the
nine allowed labels. It is sent to the model as a structured-output schema and validated again locally.

## Worker (`src/`)

| Route | Auth | Purpose |
|---|---|---|
| `GET /api/health` | none | `{ok, storage}` only, no data |
| `POST /api/auth/login`, `/logout`, `GET /api/auth/me` | session | resident login (PBKDF2, 5-failure lock) |
| `GET /api/events`, `GET /api/events/:id` | session | list (summary + thumbnail link) / detail (record + media links) |
| `GET /api/media/events/:id/:name?exp&sig` | session **and** HMAC signature | R2 media, Range support, links expire (`MEDIA_URL_TTL_S`, 300 s) |
| `PUT /api/device/media/:id/:name` | device token | clip/frame upload to R2 |
| `POST /api/device/events` | device token | schema-validated, idempotent ingest; emails delivery + suspicious |

Storage modules (`src/storage/*.js`) are the only code that knows about D1 and R2. Until the bindings
exist, every data route returns `503 storage_not_configured`, so production deploys keep working.

D1 tables: `users`, `sessions` (SHA-256 of the cookie token), `events` (full record as JSON plus columns
for listing). R2 keys: `events/<event_id>/<file>`.

## Failure behavior

| Failure | What happens |
|---|---|
| Internet down | Keypad, latch, sensors, local log work. Vision is unavailable → classified from sensors. Events queue and upload in order later. |
| Vision returns bad JSON or errors | Retried once, then `vision.status = unavailable`; sensors-only classification. |
| Camera stream drops | Recorder reconnects with backoff and logs a gap; the event notes the gap or the missing clip. |
| Pi crash or power loss | Latch de-energizes (fail-secure) and relocks mechanically on lid close. SQLite state and queue survive. |
| Worker rejects a record as malformed | Moved aside ("dead") so later events still upload; logged on the Pi. |
| Wrong device token | Uploads retry forever (data is never dropped); error logged. |
