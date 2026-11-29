# Demo walkthrough

`/demo/` is a fictional walkthrough of the resident experience. It uses sample
records, illustrated clips, and handwritten reports. Sign in on the main site
and open `/demo/` directly to use the same Google session.

## Presenting it

1. Sign in with the project Google account and open `/demo/`. The overview shows
   the fictional box state: locked, lid closed, package collected.
2. Open one of the four sample clips. Play or scrub the illustrated sequence and
   click the ordered evidence to see the sample sensors change.
3. Read the event's report, observations and access record.
4. Open **Master report** to follow delivery, passerby, denied access and
   authorized pickup. Evidence links open the matching event report.
5. Use **Video library** to search or filter the four events. Reports download as
   text, and the master report can be printed.

## The fictional day

All times are on **October 12, 2026, America/Chicago (UTC−05:00)**.

| Event | Time | Package before → after | Access and evidence | Interpretation |
| --- | --- | --- | --- | --- |
| `EVT-001` | 10:24 AM | Empty → present | Delivery access, lid opened, placement, lid closed, latch locked | Delivery |
| `EVT-002` | 11:08 AM | Present → present | Motion only, no box contact or access request | No relevant event |
| `EVT-003` | 12:16 PM | Present → present | Invalid PIN, access denied, lid handled but stays closed | Possibly suspicious, resident review |
| `EVT-004` | 2:32 PM | Present → empty | Valid resident PIN, lid opened, removal, lid closed, latch locked | Authorized pickup |

The overview therefore shows the box empty, the lid closed and the latch locked.
The master report relates parcel sensor changes, ordered visual observations and
access records to explain why motion alone is irrelevant, why the denied attempt
did not remove the parcel, and why the later removal was authorized. These are
example conclusions, not measurements.

## Files

| File | Role |
| --- | --- |
| `public/demo/index.html` | Entry page, event-report dialog and toast region. Loads the data before the app. |
| `public/demo-data.js` | `window.ParcelDemo`: date, final status, event types, ordered events and the master report. |
| `public/app.js` | Hash routing (`#overview`, `#videos`, `#master`), rendering, illustrated playback, search and filters, downloads, sign-out. |
| `public/styles.css` | Tokens, layout, responsive rules, focus states, reduced motion and print styles. Google Fonts are optional. |
| `scripts/demo-smoke-test.mjs` | Local browser smoke test. |

The walkthrough runs entirely in the browser and makes no writes. Playback picks
the last evidence step whose `at` time is at or before the current position, and
seeking updates the illustration, the sample sensors and the highlighted evidence
together.

## Sample data

The data is trusted, repository-authored content. Before rendering any external
data with this code, validate it and escape every string.

```js
{
  id: "EVT-001",                    // stable ID for cards, references and exports
  timestamp: "2026-10-12T10:24:00-05:00",
  time: "10:24 AM",                 // display text for this snapshot
  type: "delivery",                 // key into ParcelDemo.types
  duration: 24,                     // illustrated clip length in seconds
  title: "A delivery arrives",
  summary: "Short card description",
  report: "Individual report prose",
  before: false, after: true,       // package presence at the start and end
  authentication: "Delivery access",
  outcome: "Package secured",
  person: "courier",                // illustration role, not an identity
  findings: ["Observation"],
  steps: [{
    at: 0,                          // seconds into the clip, ascending
    label: "Courier approaches",
    detail: "Description of the evidence",
    lid: "closed", package: false, lock: "locked",
    position: 0                     // illustration: approach, box or departure
  }]
}
```

`types` sets badge labels, colors and icons, with a neutral fallback for unknown
types. New types may also need illustration changes. Each
`master.insights[].references` entry must name an event in `events`. When
changing the scenario, update dates, package states, steps, the final `status`,
the master report and its references, and any copy that counts the four events.

## Smoke test

```sh
npm run test:demo
```

It checks `/api/secret-check` and the static fallback, then drives `/demo/` in a
headless browser served from a temporary local server. It needs Node.js 22+ and
Chrome or Edge. Set `CHROME_PATH` for a browser in a non-standard location.
Screenshots and downloads go to the ignored `.wrangler/demo-qa/` folder.
