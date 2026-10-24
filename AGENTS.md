# ParcelSentinel contributor and agent guide

Read `PROJECT_CONTEXT.md` first, especially its **Current agreed milestone**. It is a living context document; update it when the user/team changes the scope. Then read `docs/PROTOTYPE_DESIGN.md` for the implemented architecture, design decisions, data contract, limitations, and integration roadmap. `README.md` covers running and presenting the demo.

## Current scope

The main site at `/` is a Google-authenticated camera dashboard restricted to csce483gate@gmail.com. The fictional professor walkthrough at `/demo/` uses that same session; no demo password or workspace-key login remains. `/live/` redirects to `/`. Read `docs/GOOGLE_SIGNIN.md` for the authentication contract. The camera pilot accepts up to five real Reolink events and prepares sampled-frame AI reports. Read `docs/CAMERA_PILOT.md` for activation and validation status; implemented code does not mean production ingestion or AI is enabled. Never put private video behind only the demo login.

## Development boundaries

- Preserve the existing Cloudflare Worker, `wrangler.jsonc`, and automatic deployment from GitHub `main`. Do not migrate hosting or add paid infrastructure unless requested.
- Keep the frontend buildless and dependency-light unless a concrete requirement warrants changing it. Data belongs in `public/demo-data.js`; interaction/rendering in `public/app.js`; styling in `public/styles.css`.
- Preserve `/api/secret-check` without exposing its value. Never restore the old demo credentials or viewer-key login; all real keys and session secrets remain on the backend.
- Never commit `.env`, `.dev.vars`, their private variants, or generated `.wrangler` artifacts. Empty `.env.example` and `.dev.vars.example` templates are tracked intentionally. Choose one local env-file format; production secrets are configured in Cloudflare.
- The AI/cloud/dashboard must never directly control the physical lock. Access authority remains local and deterministic.
- Keep event chronology, report conclusions, and final package state consistent. Label fictional or simulated evidence clearly.
- Document material architecture or scope changes in the handoff and context files so teammates and future agents retain the reasoning.

## Verification

Run `npm run test:auth`, `npm run test:camera`, `npm run test:bridge`, syntax checks, `npm run test:demo`, and `npm exec wrangler deploy -- --dry-run` for material frontend changes. The browser smoke check uses local Chrome/Edge; `CHROME_PATH` can point to another Chrome-compatible executable. It writes only ignored QA artifacts under `.wrangler`. See the handoff for details. Publishing/pushing remains governed by the user's current instructions, not by this guide.

For computer-use agents restricted to their supported browser tool, perform equivalent demo/browser checks through that tool and record the substitution instead of running the CDP harness. Camera test fixtures and mocks must never be represented as real model results.
