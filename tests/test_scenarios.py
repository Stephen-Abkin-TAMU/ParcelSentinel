"""End-to-end scenario tests through the full edge stack in SIM mode.

The expected labels are written HERE, before running, and must also match the scenario scripts.
"""

import pytest

from edge.capture import ffmpeg
from edge.sim.runner import run_scenario
from edge.sim.scenarios import BY_NAME

EXPECTED = {
    "normal_delivery": ["delivery"],
    "authorized_retrieval": ["authorized_retrieval"],
    "pass_by": ["no_relevant_event"],
    "unauthorized_attempt": ["potentially_suspicious"],
    "reordered_sequence": ["potentially_suspicious"],
    "internet_disconnect": ["no_relevant_event", "authorized_retrieval"],
}


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    work = tmp_path_factory.mktemp("sim")
    return {name: run_scenario(BY_NAME[name], work) for name in EXPECTED}


@pytest.mark.parametrize("name", list(EXPECTED))
def test_scenario_class(results, name):
    assert BY_NAME[name].expected == EXPECTED[name], "scenario script and test disagree"
    r = results[name]
    assert r.classes == EXPECTED[name], [rec["classification_trace"] for rec in r.records]


def test_every_record_reached_the_cloud_and_passed_the_shared_schema(results):
    for name, r in results.items():
        assert [e["event_id"] for e in r.cloud_events] == [rec["event_id"] for rec in r.records], name


def test_delivery_releases_latch_once_for_the_pulse(results):
    r = results["normal_delivery"]
    assert r.latch_high_times, "delivery key should release the latch"
    span = r.latch_high_times[-1] - r.latch_high_times[0]
    assert 4.5 <= span <= 5.5


def test_unauthorized_attempt_never_releases_latch(results):
    r = results["unauthorized_attempt"]
    assert r.latch_high_times == []
    log = [(e["kind"], e["value"]) for e in r.records[0]["state_log"]]
    assert ("lockout", "started") in log
    assert ("pin", "rejected_locked_out") in log
    assert any("held shut by the latch" in w for w in r.world_log)


def test_reordered_differs_from_in_order(results):
    in_order = results["authorized_retrieval"].records[0]
    reordered = results["reordered_sequence"].records[0]
    pairs = lambda rec: sorted({(e["kind"], e["value"]) for e in rec["state_log"] if e["kind"] in {"pin", "lid", "package"}})  # noqa: E731
    assert pairs(in_order) == pairs(reordered)
    assert in_order["event_class"] != reordered["event_class"]


def test_internet_disconnect(results):
    r = results["internet_disconnect"]
    # Latch stays locked through the outage until the valid PIN at +22 s.
    assert r.latch_high_times and r.latch_high_times[0] >= 22.0
    # PIN retrieval works offline; vision is unavailable so classification uses sensors alone.
    assert all(rec["vision"]["status"] == "unavailable" for rec in r.records)
    # Nothing reached the cloud while offline; afterwards both arrived in order.
    assert r.uploaded_before_reconnect == 0
    assert [e["event_class"] for e in r.cloud_events] == EXPECTED["internet_disconnect"]
    assert r.queue_counts["pending"] == 0


@pytest.mark.skipif(not ffmpeg.have_ffmpeg(), reason="ffmpeg not installed")
def test_media_was_captured_and_uploaded(results):
    rec = results["normal_delivery"].records[0]
    assert f"events/{rec['event_id']}/clip.mp4" in rec["media_keys"]
    assert sum(k.endswith(".jpg") for k in rec["media_keys"]) == 8
    assert rec["observations"], "stub vision should have produced observations"
