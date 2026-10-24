# ParcelSentinel interface system

## Intent and domain

The project team opens this workspace to find a camera event, watch the original clip, read its summary, and follow evidence across events. Keep it calm, legible, and useful during repeated testing. Domain: doorstep, parcel, camera view, timestamp, detection, evidence, collection budget. The visual world includes foliage green, off-white siding, dark camera housing, pale concrete, and amber status lights.

The signature is the relationship between a timestamped clip and its event report, carried into numbered master-report source links. Prefer this evidence structure to generic dashboard decoration. Reject slogan-led headings, isolated metric cards, and a dominant gradient report banner; use direct titles, inline counts, and a dedicated report view.

## Foundations

- Keep the existing green identity: ink #253c34, muted #64736b, accent #235c45, selected background #e8f0e9, canvas #f8faf7, paper #ffffff, line #dfe5df. Amber #835b22 denotes paused collection, red #a03333 denotes deletion.
- Depth uses light borders and white surfaces; no gradients, glass, or decorative shadows. Sidebar shares the canvas.
- Typography: Helvetica Neue with local sans-serif fallbacks, deliberately chosen for quiet utility without new font downloads. Body 14px; metadata 11–13px; event summary 16px; section 18px; page 28px. Hierarchy comes from weight, spacing, and color as well as size. Counts/timestamps use tabular numerals.
- Spacing uses a 4px base: 8, 12, 16, 20, 24, 28, 32, 40, 48. Desktop navigation 224px; content capped at 1200px. Desktop content padding 24–64px, mobile 20px.
- Controls have 6px corners and 40px minimum height (44px on mobile). Panels use 8px corners. Focus rings remain visible; disabled controls use a neutral background and not-allowed cursor.

## View and component intent

- Sign-in: make the Google button the focus. Compact title, account identity, one-line task description. No marketing panel or invented illustration.
- Overview: event review leads. Direct title, factual collection status, inline counts, then the two most recent clip/report pairs. Empty state explains why the library is empty without a demo link. The sample walkthrough is temporarily hidden from the main UI; its protected route remains available for later restoration.
- Library: all saved events with a single search input. Timestamp identifies each event; original video and report are adjacent on desktop and stacked on mobile. Deletion is a quieter secondary action. Video players show a real first-frame poster before playback, derived from their private contact sheet.
- Master report: readable prose leads, source events follow, inference details are expandable. No duplicate full report on the overview.
- Status strip: distinguish uploads enabled from bridge health (unknown), and full storage or queued AI reporting from an ordinary empty library. Never show “online” without telemetry.
- Native buttons, links, details, video, and dialog retain their keyboard behavior. Loading, empty, paused, error, search-empty, and disabled states are part of the design.

## Review

Use real production state for final screenshots. Populated local fixtures must be labeled as fixtures. Check desktop/mobile widths, keyboard focus, search/clear, source navigation, deletion cancellation, Google sign-in, and old demo navigation. Preserve authorization and current storage/report allowances during visual work.

Primary reference: https://github.com/Dammyjay93/interface-design/blob/main/.claude/skills/interface-design/SKILL.md
