import json
import sqlite3

from controller.journal import EventJournal
from controller.app import Controller
from auth import CredentialStore
from hal import Event, EventType
from hal.mock import MockHAL


def rows(path):
    with sqlite3.connect(path) as db:
        return db.execute("SELECT boot_id,sequence,kind,data FROM device_events ORDER BY rowid").fetchall()


def test_persistence_restart_and_pin_exclusion(tmp_path):
    path = tmp_path / "events.db"
    for _ in range(2):
        journal = EventJournal(path)
        journal.record("pin_entered", {"pin": "123456"})
        journal.record("package_placed", {"weight_g": 500, "pin": "123456"})
        journal.close()
    saved = rows(path)
    assert len(saved) == 2
    assert saved[0][0] != saved[1][0]
    assert [r[1] for r in saved] == [1, 1]
    assert all(json.loads(r[3]) == {"weight_g": 500} for r in saved)


def test_capacity_keeps_history_and_reports_loss(tmp_path):
    path = tmp_path / "events.db"
    journal = EventJournal(path, max_events=1)
    journal.record("door_opened")
    journal.record("door_closed")
    journal.close()
    assert len(rows(path)) == 1
    assert journal.dropped == 1


def test_controller_records_decisions_without_pin(tmp_path):
    path = tmp_path / "events.db"
    journal = EventJournal(path)
    with MockHAL() as hal:
        store = CredentialStore(":memory:", iterations=1000)
        store.create("retrieval", pin="736251")
        ctl = Controller(hal, store, journal=journal)
        ctl.handle(Event(EventType.PIN_ENTERED, data={"pin": "736251"}))
        ctl.handle(Event(EventType.PIN_ENTERED, data={"pin": "999111"}))
        store.close()
    journal.close()
    saved = rows(path)
    assert [r[2] for r in saved] == ["access_granted", "unlock_result", "access_denied"]
    assert json.loads(saved[1][3])["confirmed"] is True
    assert "736251" not in str(saved) and "999111" not in str(saved)


def test_recording_failure_does_not_block_unlock():
    class BrokenJournal:
        def record(self, *args, **kwargs):
            raise OSError("disk failed")
    with MockHAL() as hal:
        store = CredentialStore(":memory:", iterations=1000)
        store.create("retrieval", pin="736251")
        ctl = Controller(hal, store, journal=BrokenJournal())
        ctl.handle(Event(EventType.PIN_ENTERED, data={"pin": "736251"}))
        assert hal.latch_is_unlocked()
        store.close()
