# ParcelSentinel

Texas A&M CSCE 483 capstone · Team GateKeepers

A resident dashboard prototype demonstrating package status, individual video-event reports, and a master report that connects evidence across time. Hosted by the existing Cloudflare Worker setup.

Website: [parcelsentinel.stephen122204.workers.dev](https://parcelsentinel.stephen122204.workers.dev/)

## Camera event pilot

Open [Camera workspace](https://parcelsentinel.stephen122204.workers.dev/live/) for five saved real clips and their generated summaries. This has separate authentication; the public demo login cannot access camera data.

The pilot accepts **five unique events total**, keeps each full MP4 (up to 8 MiB), and analyzes up to six frames from the first ten seconds. A local read-only Gmail bridge delivers attachments while it is running. Each clip has a Delete button with confirmation. The Master report combines up to five latest saved event summaries and links back to their clips. Reports are visual interpretations, not lock/access decisions. Deleting a website clip leaves Gmail/Mac copies untouched and does not reset the pilot limit.

See [camera setup and validation](docs/CAMERA_PILOT.md). The five-event pilot is full and the bridge has stopped at its cap. Existing clips and individual/master reports remain available. Future collection needs an explicit budget change and a running bridge; operating instructions are in the guide. Local development and branch previews keep ingestion and AI disabled. No paid plan is required for the bounded pilot.

## Run locally

Requires a current Node.js installation.

```sh
npm install
npm run dev
```

Open the local URL printed by Wrangler (usually `http://localhost:8787`). Sign in with **user1** / **example**.

## Professor demo walkthrough

1. Sign in and show the box state: locked, lid closed, package collected.
2. Open one of the four sample clips. Play or scrub its illustrated sequence and click the ordered evidence to see the sample sensors change.
3. Review the event's report, observations, and access record.
4. Open **Master report** to follow delivery → passerby → denied access → authorized pickup. Evidence links open the corresponding event report.
5. Use **Video library** to search or filter the four events. Reports can be downloaded as text, and the master report can be printed.

All activity in the original demo at `/` is fictional sample data dated October 12, 2026. Clips are illustrated simulations, not real footage. Reports are handwritten examples; no VLM, camera, notification service, or hardware is connected. The hardcoded browser login is only a demo gate; sample files are public. The demo session lasts until sign-out or closing the tab.

## Files and integration boundaries

- `public/demo-data.js`: sample status, event types, ordered sensor evidence, and report content.
- `public/app.js`: login, dashboard, library, report views, and simulated clip playback.
- `public/styles.css`: responsive light/green design and print layout. Google Fonts are optional; local sans-serif fallbacks work without network access.
- `src/index.js`: existing Worker API and static asset fallback. `/api/secret-check` checks configuration without returning a secret value.
- `wrangler.jsonc`: existing Cloudflare Worker and asset configuration.
- `PROJECT_CONTEXT.md`: evolving scope and project architecture.
- `docs/PROTOTYPE_DESIGN.md`: implementation decisions, data contract, visual direction, limitations, and future integration roadmap.
- `AGENTS.md`: quick contributor/agent instructions and verification commands.

No frontend build is needed. The separate camera pilot adds bounded private media, server-side authentication, and model inference. Device records and outgoing report notifications remain unconnected. Physical lock authority must remain local and deterministic.

## Future environment variables and secrets

A gitignored `.env` has been created locally with empty future placeholders. On a new checkout, copy `.env.example` to `.env`. Nothing needs filling in for this prototype, and the future names are not yet wired into features.

Wrangler supports local `.env` files. If `.dev.vars` exists, it takes precedence and `.env` is not loaded; choose one format. `.dev.vars.example` is supplied as an alternative. See [Cloudflare's local environment guide](https://developers.cloudflare.com/workers/local-development/environment-variables/).

For the deployed backend, add the actual values in **Cloudflare dashboard → Workers & Pages → ParcelSentinel → Settings → Variables and Secrets → Add**, choosing **Secret** for keys and tokens. Match the variable names expected by the backend. The local `.env` is not automatically uploaded or used by production. See [Cloudflare's secrets guide](https://developers.cloudflare.com/workers/configuration/secrets/).

## Deployment

The existing automatic deployment from GitHub `main` remains in place. For an authorized manual deployment, use `npm run deploy`. Runtime secrets stay in Cloudflare or uncommitted local environment files.
