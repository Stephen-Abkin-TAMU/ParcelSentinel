"""Plain data types shared by the state layer, the access controller and the pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

# Every state-log entry is (t, kind, value). This table is the vocabulary; the JSON Schema in
# shared/event.schema.json mirrors it.
KIND_VALUES: dict[str, frozenset[str]] = {
    "package": frozenset({"present", "absent"}),
    "lid": frozenset({"open", "closed"}),
    "motion": frozenset({"active", "inactive"}),
    "latch": frozenset({"released", "engaged"}),
    "pin": frozenset({"valid", "invalid", "rejected_locked_out"}),
    "delivery_key": frozenset({"accepted", "rejected"}),
    "lockout": frozenset({"started", "ended"}),
    "camera": frozenset({"person", "motion"}),
}

ACTION_LABELS: tuple[str, ...] = (
    "approach",
    "carry_package",
    "place_package",
    "remove_package",
    "open_lid",
    "pull_or_pry_lid",
    "touch_box",
    "leave",
    "none",
)

EVENT_CLASSES: tuple[str, ...] = (
    "delivery",
    "authorized_retrieval",
    "potentially_suspicious",
    "no_relevant_event",
)


@dataclass(frozen=True)
class Entry:
    t: float
    kind: str
    value: str

    def __post_init__(self) -> None:
        if self.kind not in KIND_VALUES:
            raise ValueError(f"unknown entry kind {self.kind!r}")
        if self.value not in KIND_VALUES[self.kind]:
            raise ValueError(f"bad value {self.value!r} for kind {self.kind!r}")

    def to_dict(self) -> dict:
        return {"t": self.t, "kind": self.kind, "value": self.value}


@dataclass(frozen=True)
class Observation:
    label: str
    frame_index: int
    t: float | None = None

    def __post_init__(self) -> None:
        if self.label not in ACTION_LABELS:
            raise ValueError(f"unknown action label {self.label!r}")

    def to_dict(self) -> dict:
        return {"label": self.label, "frame_index": self.frame_index, "t": self.t}


@dataclass
class PhysicalState:
    package_present: bool = False
    lid_closed: bool = True
    motion: bool = False
    latch_released: bool = False
    last_pin_result: str | None = None
    event_active: bool = False

    def apply(self, e: Entry) -> None:
        if e.kind == "package":
            self.package_present = e.value == "present"
        elif e.kind == "lid":
            self.lid_closed = e.value == "closed"
        elif e.kind == "motion":
            self.motion = e.value == "active"
        elif e.kind == "latch":
            self.latch_released = e.value == "released"
        elif e.kind == "pin":
            self.last_pin_result = e.value

    def copy(self) -> PhysicalState:
        return PhysicalState(**asdict(self))

    def to_dict(self) -> dict:
        return {
            "package_present": self.package_present,
            "lid_closed": self.lid_closed,
            "motion": self.motion,
            "latch_released": self.latch_released,
            "last_pin_result": self.last_pin_result,
        }


@dataclass
class TrackedEvent:
    event_id: str
    t_start: float
    trigger: str
    initial: PhysicalState
    entries: list[Entry] = field(default_factory=list)
    t_end: float | None = None
    final: PhysicalState | None = None
    ended_by: str | None = None
