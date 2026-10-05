// Resident sessions (cookie) and device authentication (bearer token = Worker secret DEVICE_TOKEN).
import { getCookie, HttpError } from "./lib/http.js";
import { randomToken, sha256, timingSafeEqual } from "./lib/crypto.js";
import { createSession, deleteSession, getSessionUser } from "./storage/users.js";

export const SESSION_COOKIE = "ps_session";
const SESSION_DAYS = 7;

export function sessionCookie(token, request, maxAgeS = SESSION_DAYS * 86400) {
  // Secure is dropped only for plain-http localhost (wrangler dev).
  const secure = new URL(request.url).protocol === "https:" ? "; Secure" : "";
  return `${SESSION_COOKIE}=${token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=${maxAgeS}${secure}`;
}

export async function startSession(env, userId, request) {
  const token = randomToken();
  const expires = Date.now() + SESSION_DAYS * 86400 * 1000;
  await createSession(env.DB, await sha256(token), userId, expires);
  return sessionCookie(token, request);
}

export async function endSession(env, request) {
  const token = getCookie(request, SESSION_COOKIE);
  if (token) await deleteSession(env.DB, await sha256(token));
  return sessionCookie("", request, 0);
}

export async function currentUser(env, request) {
  const token = getCookie(request, SESSION_COOKIE);
  if (!token) return null;
  return getSessionUser(env.DB, await sha256(token));
}

export async function requireUser(env, request) {
  const user = await currentUser(env, request);
  if (!user) throw new HttpError(401, "login_required");
  return user;
}

export async function requireDevice(env, request) {
  const header = request.headers.get("authorization") || "";
  const token = header.startsWith("Bearer ") ? header.slice(7) : "";
  if (!env.DEVICE_TOKEN || !token) throw new HttpError(401, "device_auth_required");
  // Compare digests so the comparison time does not depend on the secret's length or prefix.
  if (!timingSafeEqual(await sha256(token), await sha256(env.DEVICE_TOKEN))) {
    throw new HttpError(401, "device_auth_required");
  }
}
