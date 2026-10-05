import { endSession, requireUser, startSession } from "../auth.js";
import { verifyPassword } from "../lib/crypto.js";
import { error, json, readJson } from "../lib/http.js";
import { clearLoginFailures, getUserByEmail, recordLoginFailure } from "../storage/users.js";

const LOCK_MS = 5 * 60 * 1000;
// Used so a missing user takes as long as a wrong password.
const DUMMY_HASH = "pbkdf2$100000$AAAAAAAAAAAAAAAAAAAAAA$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";

export async function login(request, env) {
  const body = await readJson(request, 4096);
  const email = typeof body.email === "string" ? body.email : "";
  const password = typeof body.password === "string" ? body.password : "";
  if (!email || !password) return error(400, "missing_credentials");

  const user = await getUserByEmail(env.DB, email);
  const now = Date.now();
  if (user && user.locked_until > now) return error(429, "too_many_attempts", "Try again in a few minutes.");
  const ok = await verifyPassword(password, user ? user.password_hash : DUMMY_HASH);
  if (!user || !ok) {
    if (user) await recordLoginFailure(env.DB, user.id, now + LOCK_MS);
    return error(401, "invalid_credentials", "Email or password is incorrect.");
  }
  await clearLoginFailures(env.DB, user.id);
  const cookie = await startSession(env, user.id, request);
  return json({ user: { email: user.email } }, 200, { "set-cookie": cookie });
}

export async function logout(request, env) {
  const cookie = await endSession(env, request);
  return json({ ok: true }, 200, { "set-cookie": cookie });
}

export async function me(request, env) {
  const user = await requireUser(env, request);
  return json({ user: { email: user.email } });
}
