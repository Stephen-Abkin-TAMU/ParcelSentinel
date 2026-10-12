# ParcelSentinel contributor and agent guide

Read `PROJECT_CONTEXT.md` first, especially its **Current agreed milestone**. It is a living context document; update it when the user/team changes the scope. Then read `docs/PROTOTYPE_DESIGN.md` for the implemented architecture, design decisions, data contract, limitations, and integration roadmap. `README.md` covers running and presenting the demo.

## Current scope

This is a professor-facing capstone prototype using fictional sample data, a browser-only demo login (`user1` / `example`), illustrated mock clips, individual reports, and a master report. No model, real video storage, hardware connection, notifications, or production authentication is implemented. Do not imply these integrations are live.

## Development boundaries

- Preserve the existing Cloudflare Worker, `wrangler.jsonc`, and automatic deployment from GitHub `main`. Do not migrate hosting or add paid infrastructure unless requested.
- Keep the frontend buildless and dependency-light unless a concrete requirement warrants changing it. Data belongs in `public/demo-data.js`; interaction/rendering in `public/app.js`; styling in `public/styles.css`.
- Preserve `/api/secret-check` without exposing its value. Treat the demo credentials as intentionally public; all real keys, tokens, and passwords remain backend secrets.
- Never commit `.env`, `.dev.vars`, their private variants, or generated `.wrangler` artifacts. Empty `.env.example` and `.dev.vars.example` templates are tracked intentionally. Choose one local env-file format; production secrets are configured in Cloudflare.
- The AI/cloud/dashboard must never directly control the physical lock. Access authority remains local and deterministic.
- Keep event chronology, report conclusions, and final package state consistent. Label fictional or simulated evidence clearly.
- Document material architecture or scope changes in the handoff and context files so teammates and future agents retain the reasoning.

## Verification

Run syntax checks, `npm run test:demo`, and `npm exec wrangler deploy -- --dry-run` for material frontend changes. The browser smoke check uses local Chrome/Edge; `CHROME_PATH` can point to another Chrome-compatible executable. It writes only ignored QA artifacts under `.wrangler`. See the handoff for details. Publishing/pushing remains governed by the user's current instructions, not by this guide.
