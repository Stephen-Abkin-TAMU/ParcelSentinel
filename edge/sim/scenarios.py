"""The six validation scenarios as timed scripts.

Each step is (seconds from scenario start, action, argument). The expected class for every event
is written here, before anything runs. Actions:
  motion True/False      PIR output
  package True/False     break-beam (package present / absent)
  lid_open               resident/courier lifts the lid: it only opens if the latch is released
  force_lid              lid forced open regardless of the latch (pry that succeeds)
  lid_close              lid closed (the latch relocks mechanically)
  keys "<keys>"          keypad presses, e.g. SIM_PIN + "*"
  network True/False     Internet up/down (cloud uploads and the hosted vision model)
"""

from __future__ import annotations

from dataclasses import dataclass, field

SIM_PIN = "2468"  # sim-only PIN, set fresh in every sim run; never a real resident PIN


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    expected: list[str]
    package_initially: bool
    fixture: str
    vision_actions: list[dict]
    steps: list[tuple[float, str, object]]
    network_initially: bool = True
    duration_s: float = 40.0
    notes: list[str] = field(default_factory=list)


def _a(*pairs: tuple[str, int]) -> list[dict]:
    return [{"label": label, "frame_index": i} for label, i in pairs]


SCENARIOS: list[Scenario] = [
    Scenario(
        name="normal_delivery",
        title="1. Normal delivery",
        expected=["delivery"],
        package_initially=False,
        fixture="delivery",
        vision_actions=_a(("approach", 0), ("carry_package", 1), ("open_lid", 3), ("place_package", 4), ("leave", 7)),
        steps=[
            (0.0, "motion", True),
            (3.0, "keys", "#"),
            (4.0, "lid_open", None),
            (6.0, "package", True),
            (8.0, "lid_close", None),
            (10.0, "motion", False),
        ],
    ),
    Scenario(
        name="authorized_retrieval",
        title="2. Authorized retrieval",
        expected=["authorized_retrieval"],
        package_initially=True,
        fixture="retrieval",
        vision_actions=_a(("approach", 0), ("open_lid", 2), ("remove_package", 4), ("leave", 7)),
        steps=[
            (0.0, "motion", True),
            (2.0, "keys", SIM_PIN + "*"),
            (3.0, "lid_open", None),
            (5.0, "package", False),
            (7.0, "lid_close", None),
            (9.0, "motion", False),
        ],
    ),
    Scenario(
        name="pass_by",
        title="3. Pass-by (no event)",
        expected=["no_relevant_event"],
        package_initially=True,
        fixture="passby",
        vision_actions=_a(("approach", 1), ("leave", 5)),
        steps=[(0.0, "motion", True), (4.0, "motion", False)],
    ),
    Scenario(
        name="unauthorized_attempt",
        title="4. Unauthorized attempt (failed PINs + pry, latch never released)",
        expected=["potentially_suspicious"],
        package_initially=True,
        fixture="tamper",
        vision_actions=_a(("approach", 0), ("touch_box", 2), ("pull_or_pry_lid", 5), ("leave", 7)),
        steps=[
            (0.0, "motion", True),
            *[(1.0 + i, "keys", "1357*") for i in range(5)],
            (6.5, "keys", "9999*"),
            (7.0, "lid_open", None),
            (12.0, "motion", False),
        ],
        notes=["5 failures trigger the keypad lockout; the 6th attempt is rejected while locked out",
               "the lid stays shut because the latch is never released"],
    ),
    Scenario(
        name="reordered_sequence",
        title="5. Reordered sequence (retrieval actions, wrong order)",
        expected=["potentially_suspicious"],
        package_initially=True,
        fixture="tamper",
        vision_actions=_a(("approach", 0), ("pull_or_pry_lid", 1), ("remove_package", 3), ("leave", 7)),
        steps=[
            (0.0, "motion", True),
            (1.0, "force_lid", None),
            (2.0, "package", False),
            (3.0, "keys", SIM_PIN + "*"),
            (5.0, "lid_close", None),
            (7.0, "motion", False),
        ],
        notes=["same actions as scenario 2 (PIN, lid open, package removed, lid closed) in a different order"],
    ),
    Scenario(
        name="internet_disconnect",
        title="6. Internet disconnect",
        expected=["no_relevant_event", "authorized_retrieval"],
        package_initially=True,
        fixture="retrieval",
        vision_actions=_a(("approach", 0), ("open_lid", 2), ("remove_package", 4), ("leave", 7)),
        network_initially=False,
        steps=[
            (1.0, "motion", True),
            (4.0, "motion", False),
            (20.0, "motion", True),
            (22.0, "keys", SIM_PIN + "*"),
            (23.0, "lid_open", None),
            (25.0, "package", False),
            (27.0, "lid_close", None),
            (28.0, "motion", False),
            (45.0, "network", True),
        ],
        duration_s=120.0,
        notes=["network is down from the start: vision unavailable, uploads queue up",
               "the latch stays locked through the outage until the valid PIN",
               "queued events upload in order once the network returns"],
    ),
]

BY_NAME = {s.name: s for s in SCENARIOS}
