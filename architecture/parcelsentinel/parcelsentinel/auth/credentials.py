"""Temporary PIN credentials and attempt logging (SQLite).

The ESP32 only forwards typed PINs; this module decides whether a PIN opens
the box. Rules:
  * PINs are 4-8 digits, generated randomly (6 digits by default).
  * Each PIN has a purpose: "delivery" (only accepted while the box is empty)
    or "retrieval" (accepted any time). It expires after ttl_s and after
    max_uses successful uses, and can be revoked.
  * PINs are stored as PBKDF2-HMAC-SHA256 hashes under one per-database salt,
    so a check costs a single hash plus an index lookup. A 6-digit PIN can't
    resist offline guessing, so the hash only keeps PINs from being readable
    at a glance; keep the database file private (the service user owns it).
  * After max_failures wrong PINs within failure_window_s, every attempt is
    refused for lockout_s. Attempts made during a lockout don't extend it.
  * Every attempt is logged with its outcome, never with the PIN.
"""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

PURPOSES = ("delivery", "retrieval")
PIN_MIN_LEN, PIN_MAX_LEN = 4, 8

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS credentials (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    pin_hash    BLOB NOT NULL,
    purpose     TEXT NOT NULL CHECK (purpose IN ('delivery', 'retrieval')),
    label       TEXT NOT NULL DEFAULT '',
    created_at  REAL NOT NULL,
    expires_at  REAL NOT NULL,
    max_uses    INTEGER NOT NULL CHECK (max_uses > 0),
    uses        INTEGER NOT NULL DEFAULT 0,
    revoked     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS credentials_hash ON credentials (pin_hash);
CREATE TABLE IF NOT EXISTS auth_attempts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            REAL NOT NULL,
    accepted      INTEGER NOT NULL,
    reason        TEXT NOT NULL,
    credential_id INTEGER REFERENCES credentials (id)
);
"""


def default_db_path() -> str:
    env = os.environ.get("PARCELSENTINEL_DB")
    if env:
        return env
    state_dir = Path("/var/lib/parcelsentinel")  # systemd StateDirectory
    return str(state_dir / "parcelsentinel.db") if state_dir.is_dir() else "parcelsentinel.db"


@dataclass(frozen=True)
class Credential:
    id: int
    purpose: str
    label: str
    created_at: float
    expires_at: float
    max_uses: int
    uses: int
    revoked: bool

    def active(self, now: float) -> bool:
        return not self.revoked and self.uses < self.max_uses and now < self.expires_at


@dataclass(frozen=True)
class Decision:
    accepted: bool
    # ok | bad_format | unknown | expired | used_up | revoked | wrong_state | locked_out
    reason: str
    credential: Optional[Credential] = None
    locked_until: Optional[float] = None


class CredentialStore:
    def __init__(self, path: Optional[str] = None, *, iterations: int = 200_000,
                 max_failures: int = 5, failure_window_s: float = 300.0,
                 lockout_s: float = 300.0, clock: Callable[[], float] = time.time) -> None:
        self.path = path or default_db_path()
        self.iterations = iterations
        self.max_failures = max_failures
        self.failure_window_s = failure_window_s
        self.lockout_s = lockout_s
        self._clock = clock
        self._mutex = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        row = self._db.execute("SELECT value FROM meta WHERE key = 'salt'").fetchone()
        if row is None:
            self._salt = secrets.token_bytes(16)
            self._db.execute("INSERT INTO meta (key, value) VALUES ('salt', ?)", (self._salt,))
        else:
            self._salt = bytes(row["value"])

    def close(self) -> None:
        self._db.close()

    # ---- helpers -------------------------------------------------------------
    def _hash(self, pin: str) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", pin.encode(), self._salt, self.iterations)

    @staticmethod
    def _row(r: sqlite3.Row) -> Credential:
        return Credential(r["id"], r["purpose"], r["label"], r["created_at"], r["expires_at"],
                          r["max_uses"], r["uses"], bool(r["revoked"]))

    @staticmethod
    def valid_format(pin: str) -> bool:
        return isinstance(pin, str) and pin.isascii() and pin.isdigit() \
            and PIN_MIN_LEN <= len(pin) <= PIN_MAX_LEN

    def _active_with_hash(self, h: bytes, now: float) -> list:
        rows = self._db.execute("SELECT * FROM credentials WHERE pin_hash = ?", (h,)).fetchall()
        return [c for c in map(self._row, rows) if c.active(now)]

    # ---- management ----------------------------------------------------------
    def create(self, purpose: str, *, ttl_s: float = 24 * 3600, max_uses: int = 1,
               label: str = "", pin: Optional[str] = None, digits: int = 6) -> tuple:
        """Create a credential. Returns (pin, Credential); the PIN is shown only here."""
        if purpose not in PURPOSES:
            raise ValueError(f"purpose must be one of {PURPOSES}")
        if ttl_s <= 0 or max_uses < 1:
            raise ValueError("ttl_s must be positive and max_uses >= 1")
        if not PIN_MIN_LEN <= digits <= PIN_MAX_LEN:
            raise ValueError(f"digits must be {PIN_MIN_LEN}-{PIN_MAX_LEN}")
        if pin is not None and not self.valid_format(pin):
            raise ValueError(f"PIN must be {PIN_MIN_LEN}-{PIN_MAX_LEN} digits")
        with self._mutex:
            now = self._clock()
            for _ in range(20):
                candidate = pin or "".join(str(secrets.randbelow(10)) for _ in range(digits))
                h = self._hash(candidate)
                if not self._active_with_hash(h, now):
                    break
                if pin is not None:
                    raise ValueError("that PIN is already active")
            else:
                raise RuntimeError("could not generate a unique PIN")
            cur = self._db.execute(
                "INSERT INTO credentials (pin_hash, purpose, label, created_at, expires_at, max_uses)"
                " VALUES (?, ?, ?, ?, ?, ?)", (h, purpose, label, now, now + ttl_s, max_uses))
            row = self._db.execute("SELECT * FROM credentials WHERE id = ?", (cur.lastrowid,)).fetchone()
        return candidate, self._row(row)

    def revoke(self, credential_id: int) -> bool:
        with self._mutex:
            cur = self._db.execute("UPDATE credentials SET revoked = 1 WHERE id = ? AND revoked = 0",
                                   (credential_id,))
        return cur.rowcount == 1

    def list(self, include_inactive: bool = False) -> list:
        with self._mutex:
            rows = self._db.execute("SELECT * FROM credentials ORDER BY id").fetchall()
        now = self._clock()
        creds = [self._row(r) for r in rows]
        return creds if include_inactive else [c for c in creds if c.active(now)]

    def recent_attempts(self, limit: int = 20) -> list:
        with self._mutex:
            rows = self._db.execute(
                "SELECT ts, accepted, reason, credential_id FROM auth_attempts "
                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---- checking ------------------------------------------------------------
    def locked_out_until(self) -> Optional[float]:
        with self._mutex:
            return self._locked_out_until(self._clock())

    def _locked_out_until(self, now: float) -> Optional[float]:
        last_ok = self._db.execute(
            "SELECT COALESCE(MAX(ts), 0) FROM auth_attempts WHERE accepted = 1").fetchone()[0]
        since = max(last_ok, now - self.failure_window_s - self.lockout_s)
        fails = [r[0] for r in self._db.execute(
            "SELECT ts FROM auth_attempts WHERE accepted = 0 AND reason != 'locked_out' "
            "AND ts > ? ORDER BY ts", (since,))]
        # Lockout starts at the max_failures-th failure inside any window.
        for i in range(self.max_failures - 1, len(fails)):
            if fails[i] - fails[i - self.max_failures + 1] <= self.failure_window_s:
                until = fails[i] + self.lockout_s
                if until > now:
                    return until
        return None

    def _log(self, now: float, decision: Decision) -> Decision:
        cid = decision.credential.id if decision.credential else None
        self._db.execute("INSERT INTO auth_attempts (ts, accepted, reason, credential_id) "
                         "VALUES (?, ?, ?, ?)", (now, int(decision.accepted), decision.reason, cid))
        return decision

    def verify(self, pin: str, *, package_present: bool) -> Decision:
        """Check a typed PIN against the box state; a success consumes one use."""
        with self._mutex:
            now = self._clock()
            until = self._locked_out_until(now)
            if until is not None:
                return self._log(now, Decision(False, "locked_out", locked_until=until))
            if not self.valid_format(pin):
                return self._log(now, Decision(False, "bad_format"))
            h = self._hash(pin)
            rows = [self._row(r) for r in self._db.execute(
                "SELECT * FROM credentials WHERE pin_hash = ? ORDER BY id DESC", (h,))]
            active = [c for c in rows if c.active(now)]
            if not active:
                if not rows:
                    reason = "unknown"
                elif rows[0].revoked:
                    reason = "revoked"
                elif rows[0].uses >= rows[0].max_uses:
                    reason = "used_up"
                else:
                    reason = "expired"
                d = self._log(now, Decision(False, reason, rows[0] if rows else None))
            else:
                cred = active[0]
                if cred.purpose == "delivery" and package_present:
                    d = self._log(now, Decision(False, "wrong_state", cred))
                else:
                    self._db.execute("UPDATE credentials SET uses = uses + 1 WHERE id = ?", (cred.id,))
                    cred = self._row(self._db.execute(
                        "SELECT * FROM credentials WHERE id = ?", (cred.id,)).fetchone())
                    return self._log(now, Decision(True, "ok", cred))
            # A failure may have just started a lockout; report it to the caller.
            until = self._locked_out_until(now)
            return Decision(False, d.reason, d.credential, until) if until else d
