import { createRemoteJWKSet, jwtVerify, SignJWT } from 'jose';

export const ALLOWED_EMAIL = 'csce483gate@gmail.com';
const SESSION = '__Host-parcel_session';
const CHALLENGE = '__Host-parcel_signin';
const SESSION_SECONDS = 7 * 24 * 3600;
const googleKeys = createRemoteJWKSet(new URL('https://www.googleapis.com/oauth2/v3/certs'));
const json = (data, status = 200, headers = {}) => Response.json(data, { status, headers: { 'Cache-Control': 'no-store', ...headers } });
const secret = env => new TextEncoder().encode(env.SESSION_SECRET);
export const authConfigured = env => typeof env.SESSION_SECRET === 'string' && env.SESSION_SECRET.length >= 32 && /^\d+-[a-z0-9]+\.apps\.googleusercontent\.com$/.test(env.GOOGLE_CLIENT_ID || '');
const cookie = (name, value, age) => `${name}=${value}; Path=/; Max-Age=${age}; HttpOnly; Secure; SameSite=Lax`;
function readCookie(request, name) {
  return request.headers.get('Cookie')?.split(';').map(s => s.trim()).find(s => s.startsWith(name + '='))?.slice(name.length + 1);
}
async function signed(payload, env, origin, purpose, age) {
  return new SignJWT({ ...payload, purpose }).setProtectedHeader({ alg: 'HS256' }).setIssuer(origin).setAudience('parcelsentinel').setIssuedAt().setExpirationTime(Math.floor(Date.now() / 1000) + age).sign(secret(env));
}
async function verified(token, env, origin, purpose) {
  const { payload } = await jwtVerify(token, secret(env), { algorithms: ['HS256'], issuer: origin, audience: 'parcelsentinel', maxTokenAge: purpose === 'session' ? SESSION_SECONDS : 600 });
  if (payload.purpose !== purpose) throw new Error('Wrong token purpose');
  return payload;
}
export async function session(request, env) {
  if (!authConfigured(env)) return null;
  try {
    const identity = await verified(readCookie(request, SESSION), env, new URL(request.url).origin, 'session');
    return identity.email === ALLOWED_EMAIL && typeof identity.sub === 'string' && identity.sub ? identity : null;
  } catch { return null; }
}
export async function issueSession(identity, env, origin) {
  if (identity.email !== ALLOWED_EMAIL || !identity.sub) throw new Error('Account not allowed');
  return cookie(SESSION, await signed({ email: ALLOWED_EMAIL, sub: identity.sub }, env, origin, 'session', SESSION_SECONDS), SESSION_SECONDS);
}
// Exported separately so tests verify real RSA signatures with isolated test keys.
export async function verifyGoogleCredential(credential, clientId, nonce, keys = googleKeys) {
  const { payload } = await jwtVerify(credential, keys, { algorithms: ['RS256'], issuer: ['https://accounts.google.com', 'accounts.google.com'], audience: clientId, maxTokenAge: 3600, clockTolerance: 5 });
  if (payload.email !== ALLOWED_EMAIL || payload.email_verified !== true || !payload.sub || payload.nonce !== nonce || (payload.azp && payload.azp !== clientId)) throw new Error('Account not allowed');
  return payload;
}
async function boundedJson(request) {
  const reader = request.body?.getReader();
  if (!reader) throw new Error('Missing body');
  const chunks = []; let length = 0;
  while (true) {
    const { value, done } = await reader.read(); if (done) break;
    length += value.length;
    if (length > 12000) { await reader.cancel(); throw new Error('Body too large'); }
    chunks.push(value);
  }
  return JSON.parse(await new Blob(chunks).text());
}
export async function authRoute(request, env) {
  const url = new URL(request.url), path = url.pathname;
  if (!path.startsWith('/api/auth/')) return null;
  if (path === '/api/auth/logout' && request.method === 'POST') {
    if (request.headers.get('Origin') !== url.origin) return json({ error: 'Same-origin request required.' }, 403);
    const headers = new Headers({ 'Cache-Control': 'no-store' });
    headers.append('Set-Cookie', cookie(SESSION, '', 0)); headers.append('Set-Cookie', cookie(CHALLENGE, '', 0));
    return new Response(null, { status: 204, headers });
  }
  if (!authConfigured(env)) return json({ error: 'Google sign-in is being configured. Please try again shortly.' }, 503);
  if (path === '/api/auth/me' && request.method === 'GET') {
    const identity = await session(request, env);
    return identity ? json({ email: identity.email }) : json({ error: 'Sign in with the project Google account.' }, 401);
  }
  if (path === '/api/auth/config' && request.method === 'GET') {
    const nonce = crypto.randomUUID();
    return json({ clientId: env.GOOGLE_CLIENT_ID, nonce }, 200, { 'Set-Cookie': cookie(CHALLENGE, await signed({ nonce }, env, url.origin, 'signin', 600), 600) });
  }
  if (path === '/api/auth/google' && request.method === 'POST') {
    if (request.headers.get('Origin') !== url.origin) return json({ error: 'Same-origin sign-in required.' }, 403);
    try {
      const challenge = await verified(readCookie(request, CHALLENGE), env, url.origin, 'signin');
      const input = await boundedJson(request);
      if (typeof input.credential !== 'string') throw new Error('Missing credential');
      const identity = await verifyGoogleCredential(input.credential, env.GOOGLE_CLIENT_ID, challenge.nonce);
      const headers = new Headers({ 'Cache-Control': 'no-store', 'Content-Type': 'application/json' });
      headers.append('Set-Cookie', await issueSession(identity, env, url.origin));
      headers.append('Set-Cookie', cookie(CHALLENGE, '', 0));
      return new Response(JSON.stringify({ email: ALLOWED_EMAIL }), { headers });
    } catch { return json({ error: 'Sign-in was not accepted. Use the project Google account and try again.' }, 401); }
  }
  return json({ error: 'Not found.' }, 404);
}
