# Google sign-in

The main site at `/` holds the camera overview, video library, event reports,
master report and Cabinet status. `/live/` redirects to `/`. The fictional
walkthrough at `/demo/` uses the same Google session.

## How it works

Google Identity Services supplies the sign-in button. The Worker verifies the
Google ID token with `jose` against Google's rotating keys and checks the
issuer, client audience, authorized presenter when present, expiry, token age,
a browser-bound nonce, the exact email `csce483gate@gmail.com` and
`email_verified: true`. No other address or alias is accepted.

A ten-minute signed, HttpOnly challenge cookie ties sign-in to the browser that
started it. Sign-in and sign-out require a same-origin request. The resulting
seven-day session is HMAC-signed, bound to the origin, and stored in a Secure,
HttpOnly, SameSite=Lax, host-only cookie. Signing out clears the cookies, and
rotating `SESSION_SECRET` ends every session. The website never receives a Gmail
password or Google access token.

The Worker runs before every asset. Only the sign-in page, the dashboard's
JavaScript and CSS, the favicon and the sign-in illustration are public. The demo
walkthrough, `/api/secret-check`, camera records, videos, frames, reports and
Cabinet data all need the session. The retired `/api/live/session` workspace-key
endpoint returns 410. The camera and device ingestion keys are separate from
viewer sessions and cannot view clips.

## Configuration

- Google Cloud project `neon-shelter-512623-v4` (ParcelSentinel), owned by the
  project Google account.
- Web client **ParcelSentinel website**, with authorized JavaScript origin
  `https://parcelsentinel.stephen122204.workers.dev`.
- `GOOGLE_CLIENT_ID`: the public client identifier, set in `wrangler.jsonc`.
  Previews do not inherit it.
- `SESSION_SECRET`: a random secret of at least 32 characters in Cloudflare
  secrets, separate from the ingestion keys. This ID-token flow needs no OAuth
  client secret.

The app requests sign-in identity only and needs no paid Google Cloud plan.
Google's [testing-mode exception for Sign in with Google](https://support.google.com/cloud/answer/15549945)
applies, and the server's exact-email check restricts the site whatever the
publishing status.

For local testing, use a separate Google test client with an authorized
localhost origin and a local random `SESSION_SECRET`. Never add production
secrets to branch previews. Missing configuration fails closed.

## Tests

`npm run test:auth` runs offline and never calls Google. It covers RSA
verification with test keys, wrong or unverified accounts, issuer, audience,
presenter, nonce and expiry rejection, forged or cross-origin sessions, missing
configuration, cross-site requests, sign-out and access to the demo assets.

References: [Google ID-token validation](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token),
[Google Identity Services setup](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid).
