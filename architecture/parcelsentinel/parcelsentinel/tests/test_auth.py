import sqlite3

import pytest

from auth import CredentialStore


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(clock):
    s = CredentialStore(":memory:", iterations=1000, clock=clock)
    yield s
    s.close()


def test_generated_pin_verifies_once(store):
    pin, cred = store.create("retrieval")
    assert len(pin) == 6 and pin.isdigit() and cred.max_uses == 1
    d = store.verify(pin)
    assert d.accepted and d.reason == "ok" and d.credential.uses == 1
    assert store.verify(pin).reason == "used_up"


def test_multi_use_and_expiry(store, clock):
    pin, _ = store.create("retrieval", max_uses=3, ttl_s=3600)
    assert store.verify(pin).accepted
    assert store.verify(pin).accepted
    clock.t += 3600
    assert store.verify(pin).reason == "expired"


def test_delivery_pins_open_an_occupied_box(store):
    first, _ = store.create("delivery")
    second, _ = store.create("delivery")
    multi, _ = store.create("delivery", max_uses=3)
    assert store.verify(first).accepted
    assert store.verify(second).accepted       # a package is already inside: still accepted
    assert all(store.verify(multi).accepted for _ in range(3))
    assert store.verify(multi).reason == "used_up"


def test_revoked_unknown_and_bad_format(store, clock):
    pin, cred = store.create("retrieval", pin="4821")
    assert store.revoke(cred.id) and not store.revoke(cred.id)
    assert store.verify("4821").reason == "revoked"
    assert store.verify("999999").reason == "unknown"
    for bad in ("12", "123456789", "12a4", "", "１２３４"):
        clock.t += 400  # spread out so these failures don't trigger a lockout
        assert store.verify(bad).reason == "bad_format"


def test_duplicate_active_pin_refused(store):
    store.create("retrieval", pin="5555")
    with pytest.raises(ValueError):
        store.create("delivery", pin="5555")


def test_lockout_after_repeated_failures(store, clock):
    pin, _ = store.create("retrieval", pin="482193")
    for _ in range(4):
        assert store.verify("000000").locked_until is None
        clock.t += 10
    d = store.verify("1234")          # 5th failure in the window
    assert not d.accepted and d.locked_until == pytest.approx(clock.t + 300)
    clock.t += 10
    d = store.verify(pin)            # even the right PIN is refused
    assert d.reason == "locked_out"
    clock.t += 300
    assert store.verify(pin).accepted  # lockout expired, PIN unused


def test_failures_outside_window_dont_lock(store, clock):
    for _ in range(10):
        store.verify("0000")
        clock.t += 100                                     # 4 per 300 s window at most
    assert store.locked_out_until() is None


def test_success_resets_failure_count(store, clock):
    pin, _ = store.create("retrieval", max_uses=5)
    for _ in range(4):
        store.verify("0000")
    assert store.verify(pin).accepted
    for _ in range(4):
        store.verify("0000")
    assert store.locked_out_until() is None


def test_pins_not_stored_in_clear_and_attempts_logged(tmp_path, clock):
    db = tmp_path / "creds.db"
    s = CredentialStore(str(db), iterations=1000, clock=clock)
    pin, _ = s.create("retrieval", pin="73915")
    s.verify("73915")
    s.verify("11111")
    s.close()
    raw = db.read_bytes() + (tmp_path / "creds.db-wal").read_bytes() \
        if (tmp_path / "creds.db-wal").exists() else db.read_bytes()
    assert b"73915" not in raw and b"11111" not in raw
    rows = sqlite3.connect(db).execute("SELECT accepted, reason FROM auth_attempts ORDER BY id").fetchall()
    assert rows == [(1, "ok"), (0, "unknown")]
    # Reopening keeps the salt, so existing PINs still work.
    s2 = CredentialStore(str(db), iterations=1000, clock=clock)
    pin2, _ = s2.create("delivery", pin="2468")
    assert s2.verify("2468").accepted
    s2.close()
