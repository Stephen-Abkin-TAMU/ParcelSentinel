-- ParcelSentinel D1 schema v1

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,          -- pbkdf2$<iter>$<salt>$<hash> (Web Crypto PBKDF2-SHA256)
  notify INTEGER NOT NULL DEFAULT 1,
  failed_logins INTEGER NOT NULL DEFAULT 0,
  locked_until INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,          -- SHA-256 of the cookie token; the token itself is never stored
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expires ON sessions (expires_at);

CREATE TABLE IF NOT EXISTS events (
  event_id TEXT PRIMARY KEY,
  device_id TEXT,
  t_start REAL NOT NULL,
  t_end REAL NOT NULL,
  event_class TEXT NOT NULL,
  trigger TEXT NOT NULL,
  record_json TEXT NOT NULL,            -- full record, validated against shared/event.schema.json
  received_at INTEGER NOT NULL,
  notified_at INTEGER
);
CREATE INDEX IF NOT EXISTS events_t_start ON events (t_start DESC);
CREATE INDEX IF NOT EXISTS events_class ON events (event_class, t_start DESC);
