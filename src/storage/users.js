// D1 data access for residents and sessions.

export async function getUserByEmail(db, email) {
  return db.prepare("SELECT * FROM users WHERE email = ?").bind(String(email).trim().toLowerCase()).first();
}

export async function createUser(db, email, passwordHash, now = Date.now()) {
  await db
    .prepare("INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)")
    .bind(String(email).trim().toLowerCase(), passwordHash, now)
    .run();
}

export async function recordLoginFailure(db, userId, lockUntil) {
  await db
    .prepare(
      "UPDATE users SET failed_logins = failed_logins + 1, locked_until = CASE WHEN failed_logins + 1 >= 5 THEN ? ELSE locked_until END WHERE id = ?",
    )
    .bind(lockUntil, userId)
    .run();
}

export async function clearLoginFailures(db, userId) {
  await db.prepare("UPDATE users SET failed_logins = 0, locked_until = 0 WHERE id = ?").bind(userId).run();
}

export async function createSession(db, tokenHash, userId, expiresAt, now = Date.now()) {
  await db
    .prepare("INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)")
    .bind(tokenHash, userId, expiresAt, now)
    .run();
}

export async function getSessionUser(db, tokenHash, now = Date.now()) {
  return db
    .prepare(
      "SELECT users.id, users.email FROM sessions JOIN users ON users.id = sessions.user_id WHERE sessions.token_hash = ? AND sessions.expires_at > ?",
    )
    .bind(tokenHash, now)
    .first();
}

export async function deleteSession(db, tokenHash) {
  await db.prepare("DELETE FROM sessions WHERE token_hash = ?").bind(tokenHash).run();
}

export async function notifyRecipients(db) {
  const { results } = await db.prepare("SELECT email FROM users WHERE notify = 1").all();
  return results.map((r) => r.email);
}
