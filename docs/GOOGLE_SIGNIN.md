# One website, one project account

The main site at `/` contains the real camera overview, searchable video library, per-event reports, Delete clip controls, and the latest-five master report. `/live/` redirects to `/`. The fictional professor walkthrough is at `/demo/`, behind the same Google session. Its sample sensor/lock states remain explicitly fictional; the real dashboard says those devices are not connected.

## Authentication

Google Identity Services supplies the sign-in button. The Worker verifies Google's RSA signature using `jose` and Google's rotating JWKS, issuer, client audience, authorized presenter when present, expiry, issuance age, browser-bound nonce, exact email `csce483gate@gmail.com`, and `email_verified: true`. No other address or alias is accepted. A UI email hint alone is never an authorization check.

A ten-minute signed HttpOnly challenge cookie binds sign-in to the initiating browser. Sign-in and sign-out require the exact same Origin. The resulting seven-day session is HMAC-signed, origin-bound, and stored in a Secure, HttpOnly, SameSite=Lax, host-only cookie at `/`. Signing out clears the browser cookies; rotating `SESSION_SECRET` invalidates all existing sessions. Google controls the actual account password and two-step verification. The app does not receive or store a Gmail password, Google refresh token, or Gmail access token.

The Worker runs before all assets. Only the empty login/dashboard shell, its JS/CSS, and favicon are public. The sample walkthrough/assets, infrastructure check, all camera records, originals/ranges, frames, and reports require the signed session. Old demo credentials and workspace-key cookies have no authority. `/api/live/session` returns 410. The ingestion key remains separate and can only upload, read collection status, and process queued event reports; it cannot view clips or create viewer sessions. No OAuth/client/session secret is exposed by the configuration endpoint.

## Configuration

- Google Cloud project: `neon-shelter-512623-v4` (ParcelSentinel), owned by the dedicated project Google account.
- Web client: **ParcelSentinel website**. Authorized JavaScript origin: `https://parcelsentinel.stephen122204.workers.dev`.
- `GOOGLE_CLIENT_ID`: public client identifier in production Wrangler vars. It is not a password. Previews do not inherit this value.
- `SESSION_SECRET`: random secret of at least 32 characters in Cloudflare secrets, separate from the ingestion key. Do not use the Gmail password. No OAuth client secret is needed by this Google Identity Services ID-token flow.
- `CAMERA_INGEST_KEY`: existing ingestion-only secret; read-only Gmail bridge behavior is unchanged.
- The old `CAMERA_VIEW_KEY` is no longer used, even if a retired value remains in Cloudflare or Keychain.

Google registration asks the owner to accept the API Services User Data Policy and create the client. No paid Google Cloud plan or billing account is required by this implementation. The app requests sign-in identity only. Google's [testing-mode exception for Sign in with Google](https://support.google.com/cloud/answer/15549945) applies; the server's exact-email allowlist supplies the website restriction regardless of Google publishing status.

For local authentication testing, use a separate test client with an explicitly authorized localhost origin and a local random `SESSION_SECRET`. Do not add production secrets to branch previews. Missing Google/session configuration fails closed. Use `npm run test:auth` for offline signed-token tests; it never calls Google. Local UI fixture servers must stay outside `public/` and must never be deployed.

## Verification

`npm run test:auth` covers real RSA verification with test keys, wrong account/alias, unverified email, issuer/audience/presenter/nonce/expiry rejection, forged or cross-origin sessions, missing configuration/challenge, CSRF, logout cookie clearing, and access to the sample assets. `npm run test:camera` verifies camera authorization, media ranges, inference budgets, deletion, report edits, and master behavior under the new session. `npm run test:bridge` checks the strictly read-only bridge.

Use the supported browser tool for dashboard, search, source navigation, sample walkthrough, mobile layout, sign-in/sign-out, and live playback checks when CDP tooling is unavailable. Google credentials/tokens must not appear in screenshots or committed test fixtures.

References: [Google ID-token validation](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token), [Google Identity Services setup](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid).

### October 23, 2026 validation record

All 24 automated checks passed (4 authentication, 17 camera, 3 read-only bridge), alongside JavaScript syntax checks, Git whitespace validation, and Wrangler's deployment dry run. The supported computer-use browser replaced the CDP smoke harness for this session. Local fixture checks covered navigation, library search/empty state, master source links, cancelling deletion, and the protected sample walkthrough.

Production Google sign-in with the allowed account succeeded. All five existing clips and reports remained available; an original video played successfully. Sign-out cleared the dashboard, signed-out sample navigation returned to login, returning sign-in succeeded, and reloading retained the session. Unauthenticated event and infrastructure APIs returned 401, and the retired workspace-key endpoint returned 410. No production footage was deleted and no additional inference calls were made during these checks. The browser viewport override did not apply, so a new mobile-layout verification is not claimed.
