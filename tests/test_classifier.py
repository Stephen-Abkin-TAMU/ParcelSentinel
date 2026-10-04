"""Classifier tests. The expected label is written in each test before the classifier runs."""

from edge.state.classifier import classify
from edge.state.model import Entry, Observation, PhysicalState

T0 = 1_760_000_000.0


def log(*steps: tuple[float, str, str]) -> list[Entry]:
    return [Entry(T0 + dt, kind, value) for dt, kind, value in steps]


def obs(*items: tuple[str, float]) -> list[Observation]:
    return [Observation(label, i, T0 + t) for i, (label, t) in enumerate(items)]


EMPTY = PhysicalState(package_present=False, lid_closed=True)
FULL = PhysicalState(package_present=True, lid_closed=True)

RETRIEVAL_STEPS = [
    (0.0, "motion", "active"),
    (2.0, "pin", "valid"),
    (2.1, "latch", "released"),
    (3.0, "lid", "open"),
    (5.0, "package", "absent"),
    (7.0, "latch", "engaged"),
    (8.0, "lid", "closed"),
]


# 1. normal delivery
def test_normal_delivery():
    expected = "delivery"
    entries = log(
        (0.0, "motion", "active"),
        (2.0, "delivery_key", "accepted"),
        (2.0, "latch", "released"),
        (3.0, "lid", "open"),
        (5.0, "package", "present"),
        (7.0, "latch", "engaged"),
        (9.0, "lid", "closed"),
        (12.0, "motion", "inactive"),
    )
    o = obs(("approach", 0.5), ("carry_package", 1.0), ("open_lid", 3.0), ("place_package", 5.0), ("leave", 11))
    result = classify(EMPTY, entries, o)
    assert result.event_class == expected, result.trace
    assert any("rule delivery" in line for line in result.trace)


# 2. authorized retrieval
def test_authorized_retrieval():
    expected = "authorized_retrieval"
    o = obs(("approach", 0.5), ("open_lid", 3.0), ("remove_package", 5.0), ("leave", 9.0))
    result = classify(FULL, log(*RETRIEVAL_STEPS), o)
    assert result.event_class == expected, result.trace


# 3. pass-by
def test_pass_by_is_no_relevant_event():
    expected = "no_relevant_event"
    entries = log((0.0, "motion", "active"), (4.0, "motion", "inactive"))
    result = classify(FULL, entries, obs(("approach", 1.0), ("leave", 3.0)))
    assert result.event_class == expected, result.trace


# 4. unauthorized attempt: failed PINs + pry, latch never released
def test_unauthorized_attempt():
    expected = "potentially_suspicious"
    entries = log(
        (0.0, "motion", "active"),
        *[(1.0 + i, "pin", "invalid") for i in range(5)],
        (6.0, "lockout", "started"),
        (7.0, "pin", "rejected_locked_out"),
    )
    o = obs(("approach", 0.5), ("touch_box", 2.0), ("pull_or_pry_lid", 8.0), ("leave", 12.0))
    result = classify(FULL, entries, o)
    assert result.event_class == expected, result.trace
    assert not any(e.kind == "latch" for e in entries)
    text = "\n".join(result.trace)
    assert "failed PIN" in text and "pull_or_pry_lid" in text


# 5. reordered sequence: the same actions in a different order give a different class
def test_reordered_retrieval_becomes_suspicious():
    in_order = classify(FULL, log(*RETRIEVAL_STEPS))
    assert in_order.event_class == "authorized_retrieval"

    expected = "potentially_suspicious"
    # Same entries, but the lid opens and the package leaves BEFORE the valid PIN.
    reordered = log(
        (0.0, "motion", "active"),
        (1.0, "lid", "open"),
        (2.0, "package", "absent"),
        (3.0, "pin", "valid"),
        (3.1, "latch", "released"),
        (7.0, "latch", "engaged"),
        (8.0, "lid", "closed"),
    )
    assert sorted((e.kind, e.value) for e in reordered) == sorted((k, v) for _, k, v in RETRIEVAL_STEPS)
    result = classify(FULL, reordered)
    assert result.event_class == expected, result.trace


def test_reordered_delivery_becomes_suspicious():
    expected = "potentially_suspicious"
    # Lid forced open on an empty box, package placed, delivery key pressed afterwards (rejected: not empty).
    reordered = log(
        (0.0, "motion", "active"),
        (1.0, "lid", "open"),
        (2.0, "package", "present"),
        (3.0, "delivery_key", "rejected"),
        (4.0, "lid", "closed"),
    )
    result = classify(EMPTY, reordered)
    assert result.event_class == expected, result.trace
    assert any("empty-box" in line for line in result.trace)


def test_model_order_matters_pry_after_valid_pin_is_not_suspicious():
    expected = "authorized_retrieval"
    # The model sees pull_or_pry_lid AFTER the valid PIN released the latch (resident lifting a stiff lid).
    result = classify(FULL, log(*RETRIEVAL_STEPS), obs(("pull_or_pry_lid", 3.0)))
    assert result.event_class == expected, result.trace

    expected = "potentially_suspicious"
    # The same observation BEFORE the PIN means someone pulled on a locked lid with the package inside.
    result = classify(FULL, log(*RETRIEVAL_STEPS), obs(("pull_or_pry_lid", 1.0)))
    assert result.event_class == expected, result.trace


# 6. internet disconnect: no vision, classified from sensors + keypad alone
def test_retrieval_without_vision():
    expected = "authorized_retrieval"
    result = classify(FULL, log(*RETRIEVAL_STEPS), [], vision_available=False)
    assert result.event_class == expected, result.trace
    assert any("unavailable" in line for line in result.trace)


# Sensor authority and other edge cases
def test_sensor_wins_over_model_remove_package():
    expected = "no_relevant_event"
    entries = log((0.0, "motion", "active"), (5.0, "motion", "inactive"))
    result = classify(FULL, entries, obs(("approach", 1.0), ("remove_package", 2.0), ("leave", 4.0)))
    assert result.event_class == expected, result.trace
    assert any("disagreement" in line for line in result.trace)


def test_pin_typo_then_valid_pin_is_retrieval():
    expected = "authorized_retrieval"
    steps = [(0.5, "motion", "active"), (1.0, "pin", "invalid"), *RETRIEVAL_STEPS[1:]]
    result = classify(FULL, log(*steps))
    assert result.event_class == expected, result.trace
    assert any("typo" in line for line in result.trace)


def test_failed_pin_only_is_suspicious():
    expected = "potentially_suspicious"
    result = classify(FULL, log((0.0, "motion", "active"), (1.0, "pin", "invalid")))
    assert result.event_class == expected, result.trace


def test_failed_pin_on_empty_box_is_not_suspicious():
    expected = "no_relevant_event"
    result = classify(EMPTY, log((0.0, "motion", "active"), (1.0, "pin", "invalid")))
    assert result.event_class == expected, result.trace


def test_lid_open_without_release_is_suspicious():
    expected = "potentially_suspicious"
    result = classify(FULL, log((0.0, "lid", "open"), (3.0, "lid", "closed")))
    assert result.event_class == expected, result.trace


def test_delivery_with_lid_left_open_is_incomplete_delivery():
    expected = "delivery"
    entries = log(
        (0.0, "delivery_key", "accepted"),
        (0.0, "latch", "released"),
        (1.0, "lid", "open"),
        (2.0, "package", "present"),
        (5.0, "latch", "engaged"),
    )
    result = classify(EMPTY, entries)
    assert result.event_class == expected, result.trace
    assert any("incomplete" in line for line in result.trace)


def test_delivery_key_then_no_package_is_no_relevant_event():
    expected = "no_relevant_event"
    entries = log(
        (0.0, "delivery_key", "accepted"),
        (0.0, "latch", "released"),
        (1.0, "lid", "open"),
        (3.0, "lid", "closed"),
        (5.0, "latch", "engaged"),
    )
    result = classify(EMPTY, entries)
    assert result.event_class == expected, result.trace


def test_package_removed_after_delivery_without_pin_is_suspicious():
    expected = "potentially_suspicious"
    entries = log(
        (0.0, "delivery_key", "accepted"),
        (0.0, "latch", "released"),
        (1.0, "lid", "open"),
        (2.0, "package", "present"),
        (3.0, "package", "absent"),
        (4.0, "lid", "closed"),
    )
    result = classify(EMPTY, entries)
    assert result.event_class == expected, result.trace


def test_trace_is_never_empty_and_class_is_one_of_four():
    for initial in (EMPTY, FULL):
        r = classify(initial, [])
        assert r.event_class in {"delivery", "authorized_retrieval", "potentially_suspicious", "no_relevant_event"}
        assert r.trace
