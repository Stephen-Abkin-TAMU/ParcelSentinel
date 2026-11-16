# ParcelSentinel prototype design and engineering handoff

November 16: [Device uploads](DEVICE_UPLOADS.md) implements the simplified
hardware-to-website milestone: authenticated batched uploads, deduplication and
a read-only overview feed. Production activation remains pending; camera reports
continue to use only their existing camera evidence.

November 12 integration handoff: see [INTEGRATION_PLAN.md](INTEGRATION_PLAN.md)
for the staged hardware/controller/camera integration roadmap and proposed event
contract. `npm run test:integration` now records an offline baseline. Device
telemetry, real session timelines and winch actuation remain unimplemented.


## Current camera interface — October 23 design cleanup

The production camera UI follows the project's Interface Design guidance. The implementation replaces the dark navigation rail, oversized promotional headings, metric-card grid, and gradient master banner with a quiet green/neutral system. Overview prioritizes recent events; the library pairs each timestamped original with its report; the master report has a dedicated view. Sign-in is a compact account-focused page. Collection status distinguishes enabled uploads, a paused pilot, and unavailable data; an empty library no longer promises new imports after the lifetime cap is exhausted.


Verification: 24 authentication/camera/read-only bridge checks, JavaScript syntax checks, and Wrangler dry run passed. Supported browser checks replace the CDP harness: populated and empty fixtures, paused/enabled collection, request errors, search/clear, master source links, deletion dialog cancellation/Escape, and sign-in layout. Responsive fixtures use actual 390px/768px/1440px iframe viewports; no horizontal document overflow at 390px or 768px. Test content is explicitly labeled and stays outside deployed assets. No real footage is restored or new inference triggered by this redesign.

## What this milestone demonstrates

The team asked for a polished, bare-bones website to show a professor the project vision before selecting a VLM or wiring hardware and notifications. The resident should understand the box state immediately, inspect a recorded interaction, then see how several interactions form one delivery story.

The implemented flow is:

```text
Sign in (user1 / example)
  └─ Overview: current package/lock state and four moments
       ├─ Video library: search and filter sample clips
       ├─ Event report: mock clip + ordered sensor evidence + explanation
       └─ Master report: chronology + cross-event reasoning + evidence links
```

Within this fictional demo there is no live model, camera, device connection, notification system, database, or real authentication service. All records and reports are authored examples. The demo uses only the preserved `/api/secret-check` infrastructure check.

## Decisions and their reasons

| Decision | Reason and consequence |
| --- | --- |
| Keep Cloudflare Workers and the existing static-assets binding | The team's hosting and GitHub CI/CD were already working. This milestone needs presentation work, not infrastructure replacement. |
| Plain HTML, CSS, and JavaScript; no frontend framework or build step | Three screens and one dialog do not require a new framework. Teammates can run the existing Wrangler project and inspect each layer directly. |
| A separate sample-data file | Content, report prose, and event evidence can change without rewriting the UI. It also identifies the seam for future API data. |
| A public hardcoded demo account | Explicitly requested to make the walkthrough easy. It is a browser presentation gate, not access protection; sample assets remain public. It must be replaced before private data is introduced. |
| `sessionStorage` for the demo login | Refreshing the tab preserves the walkthrough; sign-out clears it. If browser storage is unavailable, the in-memory session still works. No real password/session token is stored. |
| Hash-based navigation (`#overview`, `#videos`, `#master`) | Browser navigation works without server route additions. Direct links still show the login when signed out. Unknown routes fall back to overview after login. |
| Four events covering the four conceptual classes | Lets the professor compare normal delivery, irrelevant motion, potentially suspicious activity, and authorized removal without needing real captures. |
| Handwritten individual and master reports | Shows the intended reasoning experience while the VLM is undecided. No confidence scores, model identity, or actual inference results are invented. |
| Master-report evidence references | Makes the difference between an event summary and temporal reasoning concrete: conclusions link back to supporting events. |
| Download as `.txt`; print the master view | Provides useful presentation artifacts using browser APIs, without a PDF-generation library or backend export service. |
| No notifications or lock controls | Those features are outside the agreed milestone. The dashboard does not become an access-control authority. |
| Empty env placeholders and safe tracked examples | Teammates get a starting point for later secrets without committing real values or connecting unfinished services. |
| `package-lock.json` | Records the installed existing Wrangler dependency tree so subsequent installs are reproducible; no new dependency was added. |

## Visual direction

The default direction is a warm, light resident dashboard with a dark green sidebar. It aims to feel like a calm smart-home product and read clearly during a professor walkthrough. No separate visual preference was required to proceed; this direction remains open to team feedback.

- Pine green (`#163f36`) anchors navigation and primary actions. Warm off-white (`#f5f6f2`) keeps the page calm. Mint/lime surfaces distinguish the master report.
- Event badges use green for delivery, gray for irrelevant motion, amber for review, and blue for resident pickup. Text labels communicate the meaning independently of color.
- Manrope is used for headings and DM Sans for interface text. Google Fonts is optional; system sans-serif fallbacks keep the site usable offline.
- The hierarchy is current state → entrance overview → master-report invitation → individual moments. The master report separates ordered chronology from conclusions across events.
- The entrance illustration is reused intentionally so clips visibly refer to the same physical box. Different figures, lid states, and parcel states distinguish events.
- At narrow widths, status and clip grids collapse to two columns, report sections stack, and navigation opens through a menu button. The login becomes a single-column form.
- Form labels, visible focus rings, native modal-dialog behavior, an inert closed mobile sidebar, status/error announcements, reduced-motion handling, and print styling support accessible operation. These are implementation measures, not a formal accessibility certification.

## Fictional day and state consistency

All timestamps refer to **October 12, 2026, America/Chicago (CDT, UTC−05:00)**. This is a fixed demonstration snapshot, not the visitor's current date.

| Event | Time | Package before → after | Access/evidence | Interpretation |
| --- | --- | --- | --- | --- |
| `EVT-001` | 10:24 AM | Empty → present | Delivery access, open lid, placement, closed lid, locked latch | Delivery |
| `EVT-002` | 11:08 AM | Present → present | Motion only, no box interaction or access request | No relevant event |
| `EVT-003` | 12:16 PM | Present → present | Invalid PIN, access denied, lid interaction, lid stays closed | Potentially suspicious; resident review |
| `EVT-004` | 2:32 PM | Present → empty | Valid resident PIN before lid opening, removal, lid closes and latch locks | Authorized pickup |

The current dashboard therefore shows **collected / box empty**, **lid closed**, and **locked**. The amber interaction remains part of history even though there was no indicated removal. An invalid PIN plus lid interaction supports review; the report does not claim to establish a person's identity or intent.

The master report relates three kinds of evidence: parcel sensor transitions, ordered visual observations, and access records. It explains why motion alone is irrelevant, why the denied interaction did not remove the parcel, and why the later removal is authorized. These are example conclusions, not validated measurements.

## File map and runtime

| File | Responsibility |
| --- | --- |
| `public/index.html` | Entry document, application root, native event-report dialog, toast region. Loads demo data before application code. |
| `public/demo-data.js` | `window.ParcelDemo`: fixed date, final status, event-type metadata, ordered event records, and authored master report. |
| `public/app.js` | Scoped application state, login validation, hash routing, view rendering, illustration generation, mock playback, search/filtering, and report exports. |
| `public/styles.css` | Shared tokens, view styling, responsive rules, interaction focus states, reduced motion, and print layout. |
| `public/favicon.svg` | Package-brand favicon; the matching inline icon is used in the UI. |
| `src/index.js` | Existing Worker: configuration-only secret check, then `env.ASSETS.fetch(request)`. No changes were needed. |
| `wrangler.jsonc` | Existing Worker entry, compatibility date, `public/` asset directory, and `/api/*` worker-first routing. |
| `.env.example`, `.dev.vars.example` | Empty, intentionally tracked templates for future backend values. |
| `scripts/demo-smoke-test.mjs` | Dependency-free local browser smoke checks using Chrome DevTools Protocol and a temporary static server. |

The Worker serves public files; the frontend runs entirely in the browser. There are no writes or API mutations. Search/filter state is in memory, session state is in session storage, and report downloads are browser-generated blobs. No data persists on the server.

`render()` chooses the view and closes any active dialog/player. Event buttons refer to stable IDs through `data-event`. `openEvent(id)` looks up the record, builds the dialog, and starts at zero seconds. Playback chooses the last step whose `at` value is less than or equal to the current position. Seeking updates the illustration, sample sensor snapshot, and highlighted evidence together. Playback timers are stopped on pause, end, close, navigation, and sign-out.

## Sample data contract

The current data is trusted, repository-authored content. Do not treat the HTML rendering paths as ready for arbitrary external input. When connecting APIs, validate records and use text nodes or consistent escaping for every externally supplied string.

```js
{
  id: "EVT-001",                    // Stable ID for cards, references, exports
  timestamp: "2026-10-12T10:24:00-05:00",
  time: "10:24 AM",                 // Authored display text for this snapshot
  type: "delivery",                 // Metadata in ParcelDemo.types
  duration: 24,                      // Mock clip length in seconds
  title: "A delivery arrives",
  summary: "Short card description",
  report: "Authored individual-report prose",
  before: false, after: true,        // Package presence at event boundaries
  authentication: "Delivery access",
  outcome: "Package secured",
  person: "courier",                // Illustration role, not inferred identity
  findings: ["Authored observation"],
  steps: [{
    at: 0,                          // Seconds into the clip, in ascending order
    label: "Courier approaches",
    detail: "Description of ordered evidence",
    lid: "closed", package: false, lock: "locked",
    position: 0                     // Illustration: approach / box / departure
  }]
}
```

`types` controls badge labels/colors/icons, with a neutral fallback for unknown classes. The current illustration has delivery/retrieval-specific parcel behavior and a finite set of figure roles; new types may require an illustration change as well as metadata. `master.insights[].references` contains event IDs that must exist in `events`.

Counts on the status cards are derived from event records. Some narration and presentation copy deliberately describes this four-event day. When changing the scenario, update dates, event boundary states, steps, final `status`, authored master prose/references, navigation/teaser count copy, and export date filenames together. There is no automatic report-generation pipeline yet.

## Environment and deployment

The local `.env` is gitignored and is **not** part of a clone or deployment. Its safe template contains empty placeholders for `TEST_SECRET`, `DEVICE_API_TOKEN`, `SESSION_SECRET`, `VLM_API_KEY`, and `NOTIFICATION_API_KEY`. Only `TEST_SECRET` is consumed by existing code; future names are provisional and should be aligned with later implementation. Leave everything blank for the demo.

Wrangler reads local `.env`, but an existing `.dev.vars` takes precedence and prevents `.env` loading. Use one format. See [Cloudflare's local environment documentation](https://developers.cloudflare.com/workers/local-development/environment-variables/).

For production, teammates add actual keys/tokens in **Cloudflare → Workers & Pages → ParcelSentinel → Settings → Variables and Secrets**, using the Secret type. Local files are not automatically uploaded. The Worker receives configured values through `env`; the browser must never receive them. See [Cloudflare's secrets documentation](https://developers.cloudflare.com/workers/configuration/secrets/).

The user authorized committing and pushing this milestone to `main`. The existing Cloudflare Git integration handles the deployment. No hosting migration or manual production-secret update is part of this milestone.

Current production URL supplied by the user: [https://parcelsentinel.stephen122204.workers.dev/](https://parcelsentinel.stephen122204.workers.dev/). Treat it as the existing deployment target; do not create another hosted site for this project.

## Validation and known limits

Run:

```sh
node --check public/app.js
node --check public/demo-data.js
npm run test:demo
npm exec wrangler deploy -- --dry-run
git diff --check
```

The browser smoke script requires Node.js 22+ and Chrome/Edge. It discovers standard Windows installations; on another setup, set `CHROME_PATH` to a Chrome-compatible executable. It uses a temporary loopback static server and headless browser, then stops both. QA screenshots, browser profiles, and downloaded reports are written under ignored `.wrangler/demo-qa/` directories. Some restricted environments require permission to launch the browser or Wrangler's subprocesses.

Verified in local Chrome: rejected/accepted login, password visibility, session persistence, all four reports, play/pause/seeking, expected sensor transitions, library search/filter/empty state, master evidence links, event/master downloads, navigation, Escape dismissal, sign-out, login gating, and horizontal overflow at 390/768/1440 pixels. Browser checks reported no JavaScript exceptions. The existing Worker secret check was tested for configured/unconfigured states and non-disclosure, its static fallback was checked, and Wrangler's deployment dry run passed.

This verifies the prototype interaction and package compatibility, not production hardware behavior, model accuracy, genuine video decoding, private-data security, or an end-to-end deployment. The browser harness serves static assets for UI tests; the separate Wrangler check covers the actual packaging configuration.

## How to extend this work

1. **Revise the scenario/UI first from team feedback.** Edit the data file for sample content, keep final status and master conclusions consistent, and retain clear sample labeling.
2. **Add real footage when available.** Introduce validated media metadata and storage/access rules. Replace the simulated stage with an HTML video player; tie observed timestamps to playback while preserving the evidence timeline. Do not describe illustrated sequences as recordings.
3. **Add protected backend data and real authentication together.** Replace the public demo gate with server-validated sessions and enforce authorization on status, events, reports, and media. Hash-route guarding alone cannot protect data. Escape all external content.
4. **Integrate authenticated device records.** Keep device tokens server-side, validate incoming events, store ordered timestamps, and expose explicit status/history contracts. Never create unrestricted public event-ingestion endpoints.
5. **Choose and integrate the VLM separately.** Preserve the distinction between camera observations, sensor/access facts, interpretations, and conclusions across events. Add provenance/model information only when real. Avoid coupling UI code to one model provider.
6. **Add notifications only when requested.** Build real delivery/review triggers and failure states without changing physical lock authority.


## Brief action reports — October 23 evening

The user superseded the long-paragraph direction: report general actions and recognizable surroundings, with no parcel assumption. See CAMERA_PILOT.md for upright 30-second sampling, bounded prose, and digest-matched reanalysis. UI layout and authentication remain unchanged.

## Sign-in illustration — October 23

The user requested a parcel/shield image to the right of the Google sign-in form. A transparent kraft-and-forest-green illustration sits directly on the page canvas, without a card. The two-column layout collapses below 761px and hides the decorative image. Authentication and dashboard behavior stay unchanged. The Worker permits only `/assets/parcel-shield.png` publicly, leaving other assets session-protected.

Asset: `public/assets/parcel-shield.png` (1254×1254 transparent PNG). Created using the built-in image generation tool from the user's supplied box/shield reference.

Generation prompt:

> Use case: style-transfer. Create a website illustration based on the attached cardboard shipping box with a protective shield. Preserve the recognizable single tan parcel behind a shield at its lower-left, but simplify the dated glossy clip-art into a restrained, softly dimensional editorial illustration for ParcelSentinel's sign-in page. Warm muted kraft cardboard, dark forest-green shield (#235c45) with a thin pale sage edge; subtle cardboard texture and natural shading, no bright blue or metallic chrome. Box closed with a single strip of packing tape, simple visible folds. No words, letters, logos, labels, badges, extra props, glow or decorative background. Transparent background, centered isolated composition with modest transparent margins, square canvas. This is a supporting illustration displayed about 340px wide on the RIGHT of a calm pale green (#f8faf7) sign-in page; do not generate the page, only the box-and-shield asset.

Validation: all 33 auth/camera/bridge checks, JavaScript syntax checks, diff checks, and Wrangler deployment dry run passed. Supported browser checks substituted for the CDP harness: production sign-in rendered the illustration and real Google button; 390px and 768px layouts had no horizontal overflow; the illustration hides at 390px; keyboard Tab reaches the Google button. Desktop screenshot is saved locally in the ignored camera-pilot QA directory.

The sign-in form now uses the shared pale green card surface and faint border, with 32px desktop/20px mobile padding. The redundant workspace eyebrow is removed. The university/course line sits beneath the Google button inside the card. The Google button width is bounded by the available card width on small screens.
