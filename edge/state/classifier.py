"""Temporal event classifier.

All classification rules live in this one module. Input is the ordered state log of one event
(sensor changes, keypad/PIN results, latch pulses), the physical state at the start of the event,
and the actions the vision model reported (each tied to a frame timestamp). Output is exactly one
class plus a human-readable trace that says WHY.

Design rules enforced here (see CLAUDE.md):
- Sensors are authoritative for physical facts. Model actions that contradict the package sensor
  are logged as disagreements and ignored.
- The model only describes actions. "potentially_suspicious" is decided here, from ORDER:
  something happened while the package was present and before any valid PIN.
- Same actions in a different order can give a different class.

Rule order (first match wins):
  1. potentially_suspicious  a secure-flow violation happened while the package was present:
                             lid opened without a latch release, package went absent before any
                             valid PIN, or the model saw pull_or_pry_lid while the latch was engaged
                             and no valid PIN had been entered; or failed PIN(s) with the package
                             present and no valid PIN anywhere in the event.
                             Extension (team decision, review): forcing the lid of an EMPTY box
                             (lid opened without release, or pry seen) is also flagged.
  2. delivery                box empty -> delivery key accepted -> lid open -> package present -> lid closed
  3. authorized_retrieval    package present -> valid PIN -> latch released -> lid open
                             -> package absent -> lid closed
  4. no_relevant_event       no package, lid, PIN, or delivery-key change
  5. fallbacks               a flow that got as far as the package change but did not finish
                             (e.g. lid left open) keeps its class with a warning; anything else
                             with no violation is no_relevant_event.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from edge.state.model import Entry, Observation, PhysicalState

DELIVERY_FLOW = [("delivery_key", "accepted"), ("lid", "open"), ("package", "present"), ("lid", "closed")]
RETRIEVAL_FLOW = [
    ("pin", "valid"),
    ("latch", "released"),
    ("lid", "open"),
    ("package", "absent"),
    ("lid", "closed"),
]
RELEVANT_KINDS = {"package", "lid", "pin", "delivery_key"}


@dataclass(frozen=True)
class Classification:
    event_class: str
    trace: list[str]


@dataclass(frozen=True)
class _Violation:
    t: float
    code: str
    text: str
    package_present: bool


def _match_flow(entries: Sequence[Entry], flow: list[tuple[str, str]]) -> list[Entry] | None:
    """Find the flow steps as an in-order subsequence of the log. None if any step is missing."""
    matched: list[Entry] = []
    i = 0
    for e in entries:
        if i < len(flow) and (e.kind, e.value) == flow[i]:
            matched.append(e)
            i += 1
    return matched if i == len(flow) else None


def classify(
    initial: PhysicalState,
    state_log: Sequence[Entry],
    observations: Sequence[Observation] = (),
    vision_available: bool = True,
) -> Classification:
    log = sorted(state_log, key=lambda e: e.t)  # stable: equal timestamps keep log order
    t0 = log[0].t if log else 0.0
    t_last = log[-1].t if log else t0

    def at(t: float) -> str:
        return f"+{t - t0:.1f}s"

    trace = [
        f"start state: package {'present' if initial.package_present else 'absent'}, "
        f"lid {'closed' if initial.lid_closed else 'open'}"
    ]
    if not vision_available:
        trace.append("vision observations unavailable; classified from sensors and keypad only")

    # --- Sensor authority: drop model actions that contradict the package sensor. ---
    went_absent = any(e.kind == "package" and e.value == "absent" for e in log)
    went_present = any(e.kind == "package" and e.value == "present" for e in log)
    obs_used: list[Observation] = []
    for o in observations:
        if o.label == "remove_package" and not went_absent:
            trace.append(
                f"disagreement: model reported remove_package (frame {o.frame_index}) but the package "
                "sensor never read absent; sensor wins, package treated as present"
            )
            continue
        if o.label == "place_package" and not went_present and not initial.package_present:
            trace.append(
                f"disagreement: model reported place_package (frame {o.frame_index}) but the package "
                "sensor never read present; sensor wins"
            )
            continue
        obs_used.append(o)

    # --- Walk the merged timeline in order and collect secure-flow violations. ---
    # Sensor/keypad entries sort before model observations that share a timestamp.
    timeline: list[tuple[float, int, Entry | Observation]] = [(e.t, 0, e) for e in log]
    timeline += [(o.t if o.t is not None else t_last, 1, o) for o in obs_used]
    timeline.sort(key=lambda item: (item[0], item[1]))

    pkg = initial.package_present
    lid_closed = initial.lid_closed
    latch_released = initial.latch_released
    released_since_close = initial.latch_released or not initial.lid_closed
    valid_pin_seen = False
    any_valid_pin = any(e.kind == "pin" and e.value == "valid" for e in log)
    violations: list[_Violation] = []
    failed_with_package: list[float] = []
    failed_total = 0

    for t, _, item in timeline:
        if isinstance(item, Observation):
            if item.label == "pull_or_pry_lid":
                if valid_pin_seen or released_since_close:
                    trace.append(
                        f"{at(t)} model saw pull_or_pry_lid while the latch was legitimately released; "
                        "not counted"
                    )
                else:
                    violations.append(
                        _Violation(t, "pry", "model reported pull_or_pry_lid with no valid PIN", pkg)
                    )
            continue

        e = item
        if e.kind == "latch":
            latch_released = e.value == "released"
            if latch_released:
                released_since_close = True
        elif e.kind == "lid":
            if e.value == "open":
                if lid_closed and not released_since_close:
                    violations.append(
                        _Violation(t, "lid_without_release", "lid opened without a latch release", pkg)
                    )
                lid_closed = False
            else:
                lid_closed = True
                released_since_close = latch_released  # the latch relocks mechanically on close
        elif e.kind == "pin":
            if e.value == "valid":
                valid_pin_seen = True
            else:
                failed_total += 1
                if pkg:
                    failed_with_package.append(t)
        elif e.kind == "package":
            if e.value == "absent":
                if pkg and not valid_pin_seen:
                    violations.append(
                        _Violation(t, "package_gone", "package went absent before any valid PIN", True)
                    )
                pkg = False
            else:
                pkg = True

    # --- Rule 1: potentially_suspicious ---
    reasons = [f"{at(v.t)} {v.text} (package present)" for v in violations if v.package_present]
    if failed_with_package and not any_valid_pin:
        reasons.append(
            f"{len(failed_with_package)} failed PIN attempt(s) starting {at(failed_with_package[0])} "
            "with the package present and no valid PIN in the event"
        )
    if reasons:
        trace += ["rule potentially_suspicious: secure flow broken while the package was present"]
        trace += [f"  - {r}" for r in reasons]
        return Classification("potentially_suspicious", trace)

    empty_box = [v for v in violations if not v.package_present and v.code in {"lid_without_release", "pry"}]
    if empty_box:
        trace.append("rule potentially_suspicious (empty-box extension): the box was forced while empty")
        trace += [f"  - {at(v.t)} {v.text} (box empty)" for v in empty_box]
        return Classification("potentially_suspicious", trace)

    if failed_total and any_valid_pin:
        trace.append(f"{failed_total} failed PIN attempt(s) followed by a valid PIN; treated as a typo")

    # --- Rule 2: delivery ---
    if not initial.package_present:
        m = _match_flow(log, DELIVERY_FLOW)
        if m:
            trace.append("rule delivery: " + " -> ".join(f"{at(e.t)} {e.kind} {e.value}" for e in m))
            return Classification("delivery", trace)

    # --- Rule 3: authorized_retrieval ---
    if initial.package_present:
        m = _match_flow(log, RETRIEVAL_FLOW)
        if m:
            trace.append(
                "rule authorized_retrieval: " + " -> ".join(f"{at(e.t)} {e.kind} {e.value}" for e in m)
            )
            return Classification("authorized_retrieval", trace)

    # --- Rule 4: no_relevant_event ---
    if not any(e.kind in RELEVANT_KINDS for e in log):
        trace.append("rule no_relevant_event: trigger with no package, lid, or PIN change")
        return Classification("no_relevant_event", trace)

    # --- Rule 5: fallbacks for flows that did not finish ---
    if not initial.package_present and _match_flow(log, DELIVERY_FLOW[:3]):
        trace.append("rule delivery (incomplete): package placed after the delivery key, but the lid was "
                     "not closed by the end of the event")
        return Classification("delivery", trace)
    if initial.package_present and _match_flow(log, RETRIEVAL_FLOW[:4]):
        trace.append("rule authorized_retrieval (incomplete): package removed after a valid PIN, but the "
                     "lid was not closed by the end of the event")
        return Classification("authorized_retrieval", trace)

    trace.append("rule no_relevant_event (fallback): activity without a completed flow and without a "
                 "secure-flow violation (for example lid opened and closed with no package change)")
    return Classification("no_relevant_event", trace)
