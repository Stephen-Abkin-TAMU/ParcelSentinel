# ParcelSentinel Project Context

> Living project context: this document is a starting point, not a final specification. Update it as decisions are made with the team. The current milestone below takes precedence over older suggestions elsewhere in this document.

## Current agreed milestone — October 23, 2026

The user asked to connect Reolink camera email clips to the existing ParcelSentinel website and generate a summary for each event. This supersedes the older deferral of real ingestion and model selection below. The user subsequently requested one integrated main website with Google SSO restricted to csce483gate@gmail.com. The real dashboard is now `/`; the fictional walkthrough is `/demo/` behind the same session, and `/live/` redirects to `/`. No demo password or workspace-key login remains. See `docs/GOOGLE_SIGNIN.md`.

- Camera: Reolink Lumus Pro/E450, Front Door. Person-only email alerts reach the dedicated project Gmail account. One received attachment was verified playable, 24.9 seconds long.
- Frontend preference: follow Interface Design as the primary SaaS UI reference, with Anthropic Frontend Design and Impeccable as secondary references. Keep the product restrained, task-focused, and consistent; avoid generic AI-generated visual patterns and marketing prose. The concrete guidance and source links live in `AGENTS.md`.
- The interface cleanup implements that direction in the main camera dashboard and sign-in page; reusable decisions live in `.interface-design/system.md`. Overview leads with events, the master report has its own view, and collection status distinguishes available storage from daily AI allowance. The user deleted all five original website clips after authentication testing; deletion tombstones remain to prevent re-import.
- Retention correction: no lifetime five-clip limit. Keep clips until the user deletes them. Reserve up to 900 MB in the current free database; pause imports on storage exhaustion, never evict clips. Use 100 event-report attempts and ten master-report attempts per UTC day; save excess clips with queued reports. The bridge resumes queued work when allowance renews. Master reports use only the latest five retained events.
- Video previews use the first saved contact-sheet frame as a browser-generated poster before playback, including older clips. The timestamp strip is excluded; original video playback and private media authorization remain unchanged. No new AI call or server-side thumbnail storage is needed.
- Keep the full original clip. A 10-second sampled analysis window is a starting point for testing, not evidence that the whole interaction was captured.
- Cloudflare SQLite Durable Object stores bounded private clips and reports; Workers AI Llama 3.2 11B Vision is the selected pilot model. Free-tier resources only; no billing upgrade.
- The Gmail bridge runs on a Mac/Pi and uses read-only IMAP EXAMINE and BODY.PEEK. It never sends, labels, moves, deletes, or marks messages. It must remain running for new events to arrive; this is not a cloud Gmail trigger.
- Google ID-token verification and an exact verified-email allowlist authorize viewing; a distinct backend key authorizes ingestion. Seven-day signed, Secure, HttpOnly sessions avoid repeated login. Real footage is never served through GitHub or static assets. Gmail passwords never enter website authentication.
- Model terms were explicitly approved, Worker secrets configured, and the Gmail bridge password saved in Mac Keychain with permission. Production is active: five clips and real AI summaries are verified, including four direct Gmail imports. The original bridge exited at the old lifetime cap; continuous watch mode supersedes that behavior. No auto-start service is installed. A real master synthesis over all five revised summaries is also verified. See `docs/CAMERA_PILOT.md` and its validation record for current status.
- Added viewer-confirmed deletion of website clips/frames/reports, retaining only a digest tombstone and the lifetime processing count. A cached master report summarizes up to five latest retained event summaries on request, with source links, missing-report labels, and text download. Master generation is separately capped at ten calls per UTC day and 700 output tokens per call; it does not re-watch video.
- Report length: new event reports aim for a 3–5 sentence paragraph (60–120 words); master reports aim for 4–7 sentences (90–180 words), with shorter text when evidence is sparse. No padding or invented details. Existing event reports remain unchanged; the master style version allows regeneration from existing sources. Demo entry links are hidden in the real dashboard; the protected `/demo/` implementation is preserved for later restoration.
- Report prose should describe actions, posture, and interactions directly. Omit camera/frame/recording narration, scene decor, clothing unless essential to distinguish an action, speculative locations, and generic conclusions. Existing summaries can receive an editorial revision of their saved text without another inference call; the original summary and an explicit edited-for-clarity label are preserved. Edits require a same-origin viewer session and the expected current text, clear the cached master, and cannot restore deleted clips. New visual reports use the activity-focused prompt directly.
- Reports distinguish the camera detector from sampled visual interpretation. No identity, intent, access authorization, lock state, or package-sensor state is inferred. Physical lock authority remains local.

## Previous milestone — October 12, 2026

Build a polished, bare-bones resident website that the team can show a professor to demonstrate the vision. Preserve the existing Cloudflare Worker and GitHub deployment setup.

- One deliberately hardcoded demo account: username `user1`, password `example`. These are public, fake demo credentials, not production secrets. The browser-only login is a presentation gate, not production authentication.
- A responsive login page and dashboard showing the current sample lock, lid, and package state.
- Four fictional, prerecorded-style events with clickable individual reports: delivery, an irrelevant passerby, a potentially suspicious interaction, and authorized retrieval.
- Illustrated, playable/scrubbable mock clip sequences stand in for actual video footage. Reports show ordered observations and matching sample sensor/access states.
- A master report demonstrates intelligence across the entire event sequence, with links back to the individual evidence. All reports are handwritten sample content, not model output.
- The sample day ends after authorized pickup: package absent, lid closed, and box locked. The master report and dashboard must agree with that final state.
- No VLM has been selected. Do not select, configure, or imply a running model at this stage.
- Notifications, hardware integration, real video uploads/storage, databases, and production authentication are deferred.
- The UI uses a light dashboard with deep green accents, an illustrated entrance, and explicit sample-data labeling. Design details remain open to feedback.
- Demo content lives in `public/demo-data.js`; presentation and interaction code live in `public/styles.css` and `public/app.js`. This separation allows later replacement of sample records with real data.
- The user authorized pushing the completed prototype to GitHub `main`, using the existing Cloudflare automatic deployment.
- Current production website, supplied by the user: https://parcelsentinel.stephen122204.workers.dev/.
- A local, gitignored `.env` contains empty placeholders for later backend features; `.env.example` and `.dev.vars.example` are safe tracked templates. Use either `.env` or `.dev.vars` locally, as Wrangler gives `.dev.vars` precedence. Production keys/tokens are added manually as Cloudflare Worker secrets rather than committing or uploading the local file.

Next decisions should come from discussion and demo feedback rather than treating this context as fixed requirements.

## 1. Project Overview

ParcelSentinel is a Texas A&M University CSCE 483 Senior Capstone project by Team GateKeepers.

The project is a residential smart package-security system intended to protect unattended deliveries while also helping the resident understand what happened around the package over time.

The important distinction is that ParcelSentinel is NOT just:

- a doorbell camera,
- a basic package lockbox,
- a carrier tracking page,
- or a keypad-controlled box.

The project combines:

1. Physical package security
2. Local deterministic access control
3. Package/lid/motion sensing
4. Camera-based event observation
5. Temporal reasoning over sequences of events
6. Event classification
7. Cloud storage/backend services
8. Resident notifications
9. A web dashboard

The core idea is:

A camera can record theft but cannot physically stop it.
A lockbox can physically protect the package but does not understand what happened.
ParcelSentinel attempts to do both.

The system should provide a timestamped, classified record of important interactions with the package box.


# 2. Core User Story

A delivery driver approaches a residential package box.

The system allows the appropriate delivery flow, the driver puts the package into the box, and the box becomes secured.

Later, the resident retrieves the package through an authorized access mechanism.

While this happens, ParcelSentinel records sensor state changes and relevant camera footage.

The system should be able to distinguish events such as:

- normal package delivery,
- authorized resident retrieval,
- potentially suspicious interaction,
- irrelevant/no meaningful event.

The resident can later see these events through a website/dashboard and receive notifications for important events.


# 3. Important Safety / Architecture Principle

THE AI OR CLOUD MODEL MUST NEVER DIRECTLY CONTROL THE LOCK.

Physical access control must remain deterministic and local.

The general architecture is:

Sensors / keypad
      |
      v
Local controller
      |
      +----> deterministic lock logic
      |           |
      |           v
      |       electronic latch
      |
      +----> event/history information
                  |
                  v
              camera/media
                  |
                  v
          semantic interpretation
                  |
                  v
          temporal state logic
                  |
                  v
            event classification
                  |
                  v
             cloud backend
                  |
            +-----+------+
            |            |
            v            v
        dashboard      alerts

Internet failure must NEVER result in the box unlocking.

The lock/access-control path must continue to behave safely even if:

- Cloudflare is unavailable,
- the hosted model is unavailable,
- Internet connectivity is lost,
- the website is unavailable.

The cloud provides interpretation, records, dashboard functionality, and notifications.
It is not the authority that physically unlocks the box.


# 4. Hardware / Edge-System Context

The detailed implementation is still evolving, so avoid making unnecessary assumptions about exact GPIO pins or hardware interfaces unless the repository already defines them.

The proposal architecture includes components such as:

- commercial outdoor storage/deck box,
- Raspberry Pi-class edge computer,
- camera,
- motion sensor,
- package-presence sensor,
- lid/door sensor,
- keypad,
- electronic latch / solenoid,
- local control logic.

The proposal specifically used:

- Raspberry Pi 4
- Camera Module 3
- PIR motion sensor
- IR break-beam package sensor
- magnetic reed switch for lid state
- matrix keypad
- fail-secure electronic latch

More recent team discussion may divide responsibilities between a Pi and an ESP32/controller.

If the current repository contains newer architecture decisions, prefer those over old proposal-specific implementation details.

Conceptually:

- low-level deterministic FSM/control may live on a microcontroller/controller,
- the Pi may handle camera/network/cloud/media responsibilities,
- but the exact division should follow the newest code and team documentation.

Do not tightly couple the website to one assumed hardware implementation.


# 5. Event / Temporal Reasoning

Temporal reasoning is a major part of the capstone.

A still image is not sufficient to understand many package interactions.

For example:

Seeing:
    person + package

does not tell us whether the person:

- delivered the package,
- removed the package,
- inspected the box,
- walked past,
- attempted unauthorized access.

Therefore the project reasons about ORDERED events.

Possible sequence:

motion detected
    ->
person approaches
    ->
box opens
    ->
package becomes present
    ->
box closes
    ->
person leaves

This may indicate a delivery.

Another sequence:

package initially present
    ->
motion detected
    ->
incorrect PIN attempts
    ->
box remains locked
    ->
person manipulates box

may indicate suspicious activity.

The project should preserve timestamps and ordering so that the backend can reason about transitions rather than isolated observations.


# 6. Event Classes

The proposal uses four broad classifications:

1. Delivery
2. Authorized retrieval
3. Potentially suspicious interaction
4. No relevant event

The website/backend should be designed so these classifications can be expanded later without major redesign.

Do not hard-code presentation logic everywhere around exactly four values.

Prefer reusable event objects with fields such as:

{
    id,
    timestamp,
    eventType,
    confidence,
    description,
    sensorState,
    authenticationState,
    media,
    metadata
}


# 7. Website Purpose

The website is primarily the resident-facing interface for ParcelSentinel.

It should NOT currently become an enormous consumer SaaS application.

This is a senior-capstone prototype, so prioritize:

- clarity,
- reliability,
- understandable event history,
- easy demonstrations,
- simple integration with the hardware/backend.

The dashboard should visually communicate:

"What is the current state of my ParcelSentinel box?"

and

"What has happened recently?"


# 8. Suggested Website Dashboard

The main dashboard can contain sections similar to:

## Current Status

Example:

ParcelSentinel
System Online

Box:
LOCKED

Package:
PRESENT

Lid:
CLOSED

Last Activity:
Delivery detected at 2:43 PM


## Recent Events

Example cards/table:

2:43 PM
DELIVERY
Package placed in box
Authorized/normal event

2:44 PM
BOX CLOSED
Package secured

5:17 PM
AUTHORIZED RETRIEVAL
Resident retrieved package

or:

8:31 PM
SUSPICIOUS INTERACTION
Motion and box interaction detected
Package remained secured


Each event can eventually support:

- timestamp,
- classification,
- short description,
- relevant sensor information,
- associated image/video,
- confidence/interpretation information.


# 9. Event Detail View

Eventually, selecting an event should be able to show:

Event type
Timestamp
Description

Sensor timeline:
- motion detected
- lid opened
- package sensor changed
- lid closed

Authentication information:
- delivery flow
- valid PIN
- invalid PIN
- no authorization

Visual interpretation:
- model-generated ordered observations

Associated media:
- image
- short clip
- sampled frames

Do not expose secrets or sensitive backend credentials in any API response or page.


# 10. Notifications

The intended system includes resident notifications.

Important events include at least:

- delivery,
- potentially suspicious interaction.

Email is currently a reasonable notification mechanism.

The website should be structured so notification state could later be shown, for example:

Notification sent
Notification pending
Notification failed

but full notification infrastructure does not have to be implemented unless requested.


# 11. Current Cloud Architecture

We decided NOT to use AWS Lightsail.

Reasons included:

- possible costs,
- credit-card attachment,
- free-tier overage risk,
- team-access complexity,
- unnecessary VM/server management.

We chose Cloudflare because the immediate goal was:

- completely free hosting,
- no credit card required,
- public website,
- GitHub CI/CD,
- backend/serverless functionality,
- multiple team members able to manage deployment secrets outside GitHub.


# 12. Current Cloudflare Setup

The project is already deployed successfully using Cloudflare Workers.

GitHub repository:
Stephen-Abkin-TAMU/ParcelSentinel

Production branch:
main

Current deployment flow:

developer commits/pushes
        |
        v
GitHub main
        |
        v
Cloudflare detects commit automatically
        |
        v
Cloudflare build/deploy
        |
        v
npx wrangler deploy
        |
        v
ParcelSentinel production Worker

Automatic CI/CD has already been tested and works.

Do not replace this with AWS, Vercel, Firebase, Netlify, or another hosting system unless explicitly requested.


# 13. Current Repository / Cloudflare Structure

The Cloudflare starter currently follows roughly this structure:

ParcelSentinel/
|
|-- public/
|    |-- index.html
|    |-- styles.css
|    `-- app.js
|
|-- src/
|    `-- index.js
|
|-- wrangler.jsonc
|-- package.json
|-- .gitignore
|-- .dev.vars.example
`-- README.md

The exact repository may evolve after this context was written, so always inspect the actual repository before changing files.


# 14. Cloudflare Worker

The Worker acts as the backend/serverless API and can also serve the static site.

Current conceptual structure:

Browser
   |
   +---- static files
   |
   +---- /api/*
            |
            v
      Cloudflare Worker

Possible future backend routes may include:

GET /api/status

Returns current known box/system state.

GET /api/events

Returns recent events.

GET /api/events/:id

Returns information for one event.

POST /api/event

Allows an authorized edge device/backend component to upload an event.

POST /api/media

Possible future event-media upload flow.

These routes are conceptual unless they already exist in the repository.


# 15. Secrets

Production secrets MUST NOT be committed to GitHub.

Cloudflare runtime secrets are being used instead.

Multiple authorized project members have Cloudflare access and can manage backend deployment secrets.

A temporary test secret was created:

TEST_SECRET

The starter backend included a test endpoint that checks whether TEST_SECRET exists without returning its value.

That test was only intended to verify the Cloudflare secret infrastructure.

Real production secrets may later include things such as:

- device authentication token,
- email-service API key,
- hosted-model API key,
- database/storage credentials,
- session/authentication secret.

Never print or return secret values to the frontend.

Never hard-code real credentials in:

- JavaScript source,
- HTML,
- GitHub,
- wrangler.jsonc,
- README,
- committed .env files.

The former public demo credential exception is retired. Current website access uses Google SSO restricted to the project account. Do not restore demo passwords or a browser-only login gate.


# 16. Local Development Secrets

Local development may use:

.dev.vars

or another uncommitted environment file.

The repository already ignores local secret files.

Example files such as:

.dev.vars.example

may contain variable NAMES or fake placeholder values only.

Real credentials must remain uncommitted.


# 17. Backend Design Philosophy

Keep the backend relatively simple.

We do not need a traditional continuously-running server.

Cloudflare Worker endpoints should be enough for the current capstone website/backend.

Prefer:

- small APIs,
- simple data contracts,
- modular event handling,
- easy-to-demo flows,
- clear error handling.

Avoid unnecessarily complicated infrastructure.

Do not introduce:

- Kubernetes,
- Docker orchestration,
- microservice sprawl,
- distributed queues,
- enterprise authentication systems,

unless the project genuinely reaches a point where they are necessary.


# 18. Data Model Direction

Design the website/backend around an Event abstraction.

A useful conceptual event schema is:

{
  "id": "event-id",
  "timestamp": "ISO-8601 timestamp",
  "type": "delivery | retrieval | suspicious | irrelevant",
  "summary": "Package delivered",
  "packagePresentBefore": false,
  "packagePresentAfter": true,
  "lidState": "closed",
  "authentication": {
      "method": "delivery | pin | none",
      "success": true
  },
  "observations": [
      "person approached box",
      "lid opened",
      "package placed inside",
      "lid closed"
  ],
  "media": [],
  "confidence": null
}

This is only a conceptual model.

Do not force this exact schema if the existing backend uses something better.


# 19. Device-to-Cloud Integration

Eventually the edge device will need to send state/event information to Cloudflare.

Treat the edge device as an authenticated client.

Conceptually:

Raspberry Pi / controller
       |
       | HTTPS
       | device credential
       v
Cloudflare Worker API
       |
       +---- validate request
       |
       +---- store event
       |
       +---- optionally trigger interpretation
       |
       +---- update dashboard state
       |
       `---- optionally trigger notification

Do NOT create an unauthenticated public endpoint that allows arbitrary users to submit fake package events.


# 20. Website Design Style

The site should look like a real smart-home/security dashboard rather than a generic school webpage.

Desired feel:

- clean,
- modern,
- minimal,
- professional,
- readable,
- security-oriented,
- easy to demo to professors.

Prioritize information hierarchy over flashy animations.

The resident should be able to understand the system state in a few seconds.

Suggested hierarchy:

ParcelSentinel
Residential Package Security

[ System Online ]

Current Box State
-----------------
Locked
Package Present
Lid Closed

Recent Activity
---------------
Delivery detected
Authorized retrieval
Suspicious interaction

Event History
-------------
timestamp | classification | description


# 21. Prototype Scope

This is a six-person capstone with a total project budget around $300.

The system uses commercial/off-the-shelf modules where practical.

The engineering value is mainly in integrating:

- sensing,
- secure access,
- embedded control,
- camera capture,
- AI perception,
- temporal reasoning,
- cloud/backend,
- notifications,
- website/dashboard.

Avoid spending large amounts of time building infrastructure that does not help demonstrate those engineering objectives.


# 22. Important Requirements / Design Goals

Broad goals from the project include:

- reliably recognize package placement/removal,
- classify interactions correctly,
- reason about temporal order,
- keep suspicious false alarms reasonably low,
- notify residents quickly,
- timestamp and record classified events,
- protect privacy,
- remain appropriate for outdoor residential use,
- remain within the capstone budget.

The website supports these goals by making recorded events understandable and inspectable.


# 23. Current Development Priority

The website/cloud work is being developed incrementally.

Initial milestone already completed:

- public Cloudflare site
- GitHub repository connected
- automatic CI/CD from main
- Cloudflare Worker backend
- runtime secret support
- at least two authorized Cloudflare users able to work with deployment configuration

The next website work should build on this foundation rather than replace it.

Current work builds the presentation prototype described at the top of this document. Backend integrations remain future milestones.


# 24. How Codex Should Work on This Repository

Before modifying anything:

1. Inspect the current repository.
2. Read package.json.
3. Read wrangler.jsonc.
4. Inspect public/.
5. Inspect src/.
6. Check existing API routes.
7. Preserve the working Cloudflare deployment.
8. Preserve CI from GitHub main.
9. Preserve the secret-management approach.

When implementing something:

- make the smallest clean change needed,
- keep deployment Cloudflare-compatible,
- keep secrets server-side,
- avoid unnecessary dependencies,
- preserve backward compatibility with existing working functionality where practical.


# 25. Do Not Do These Things Without Explicit Instruction

Do not:

- migrate away from Cloudflare,
- add AWS infrastructure,
- add a paid service,
- require a credit card,
- expose secrets to the browser,
- put API keys in GitHub,
- allow the AI model to directly unlock the box,
- make Internet access necessary for safe lock operation,
- over-engineer the backend,
- assume an old hardware detail is still authoritative when newer code/docs disagree.


# 26. Most Important Mental Model

Think of ParcelSentinel as two connected but safety-separated systems.

SYSTEM A — PHYSICAL SECURITY

Sensors / keypad
       |
       v
local deterministic controller
       |
       v
fail-secure lock

SYSTEM B — UNDERSTANDING + RESIDENT AWARENESS

Sensors + camera + history
       |
       v
semantic observations
       |
       v
temporal reasoning
       |
       v
classified event
       |
       v
Cloudflare backend
       |
       +---- dashboard
       +---- event history
       +---- media
       `---- notifications

System B may inform the resident.

System B must not be allowed to compromise the safety of System A.


# 27. Current Website Goal

When working specifically on the website, optimize first for a convincing capstone demonstration.

A professor viewing the page should immediately understand:

1. whether the box is secured,
2. whether a package is inside,
3. what the latest event was,
4. whether that event was normal or suspicious,
5. when it happened,
6. what evidence/sensor history supports that classification.

Build toward that experience.
