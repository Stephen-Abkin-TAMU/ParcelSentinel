from edge.config import EventConfig
from edge.state.model import Entry, PhysicalState
from edge.state.store import StateStore
from edge.state.tracker import EventTracker

T0 = 1_000.0


def make(idle=5.0, max_s=60.0) -> EventTracker:
    ids = iter(f"ev-{i}" for i in range(100))
    return EventTracker(EventConfig(idle_end_s=idle, max_event_s=max_s), PhysicalState(), lambda: next(ids))


def test_motion_starts_event_and_idle_ends_it():
    tr = make()
    assert tr.on_entry(Entry(T0, "motion", "active")) is not None
    assert tr.check(T0 + 10) is None  # motion still active
    tr.on_entry(Entry(T0 + 2, "motion", "inactive"))
    assert tr.check(T0 + 6) is None
    ev = tr.check(T0 + 7)
    assert ev is not None and ev.ended_by == "idle" and ev.trigger == "motion"
    assert [e.kind for e in ev.entries] == ["motion", "motion"]


def test_initial_snapshot_is_state_before_trigger():
    tr = make()
    tr.on_entry(Entry(T0, "lid", "open"))
    assert tr.active.initial.lid_closed is True
    assert tr.state.lid_closed is False


def test_event_waits_for_lid_closed():
    tr = make()
    tr.on_entry(Entry(T0, "lid", "open"))
    assert tr.check(T0 + 30) is None
    tr.on_entry(Entry(T0 + 31, "lid", "closed"))
    assert tr.check(T0 + 36).ended_by == "idle"


def test_max_duration_forces_end():
    tr = make(max_s=20)
    tr.on_entry(Entry(T0, "lid", "open"))
    ev = tr.check(T0 + 20)
    assert ev.ended_by == "max_duration"


def test_motion_inactive_while_idle_is_not_a_trigger():
    tr = make()
    assert tr.on_entry(Entry(T0, "motion", "inactive")) is None
    assert tr.active is None


def test_keypad_activity_keeps_event_open():
    tr = make()
    tr.on_entry(Entry(T0, "motion", "active"))
    tr.on_entry(Entry(T0 + 1, "motion", "inactive"))
    tr.note_activity(T0 + 5)
    assert tr.check(T0 + 7) is None
    assert tr.check(T0 + 10) is not None


def test_store_tracks_state_and_log(tmp_path):
    s = StateStore(tmp_path / "state.db")
    s.init_state(PhysicalState(package_present=True), T0)
    s.record(Entry(T0 + 1, "lid", "open"))
    s.record(Entry(T0 + 2, "package", "absent"))
    cur = s.current()
    assert cur.lid_closed is False and cur.package_present is False
    assert [e.kind for e in s.log_between(T0, T0 + 5)] == ["lid", "package"]
    s.save_event({"event_id": "x", "t_start": T0, "t_end": T0 + 3, "event_class": "no_relevant_event"})
    assert s.recent_events()[0]["event_id"] == "x"
    s.close()
    # survives reopen
    s2 = StateStore(tmp_path / "state.db")
    assert s2.current().package_present is False
