"""The event record that crosses from edge to cloud.

shared/event.schema.json is the single definition. EventRecord is the typed Python view of it;
validate_record() checks a dict against the schema file itself, so both sides share one contract
(tests/test_shared_schema.py and test/shared-schema.test.js run the same samples).
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Literal

import jsonschema
from pydantic import BaseModel, ConfigDict, Field

from edge.config import REPO_ROOT

SCHEMA_PATH = REPO_ROOT / "shared" / "event.schema.json"


class BoxState(BaseModel):
    model_config = ConfigDict(extra="forbid")
    package_present: bool
    lid_closed: bool
    motion: bool | None = None
    latch_released: bool | None = None
    last_pin_result: Literal["valid", "invalid", "rejected_locked_out"] | None = None


class StateEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: float = Field(ge=0)
    kind: Literal["package", "lid", "motion", "latch", "pin", "delivery_key", "lockout", "camera"]
    value: str


class ObservationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Literal[
        "approach", "carry_package", "place_package", "remove_package", "open_lid",
        "pull_or_pry_lid", "touch_box", "leave", "none",
    ]
    frame_index: int = Field(ge=0, le=99)
    t: float | None = None


class VisionInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ok", "unavailable", "skipped"]
    provider: str | None = None
    model: str | None = None
    attempts: int | None = None
    error: str | None = None


class EventRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    event_id: str = Field(pattern=r"^[A-Za-z0-9-]{8,64}$")
    device_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    t_start: float = Field(ge=0)
    t_end: float = Field(ge=0)
    trigger: Literal["motion", "lid", "package", "keypad", "camera"]
    ended_by: Literal["idle", "max_duration"] | None = None
    initial_state: BoxState | None = None
    final_state: BoxState | None = None
    state_log: list[StateEntry]
    observations: list[ObservationModel]
    vision: VisionInfo | None = None
    event_class: Literal["delivery", "authorized_retrieval", "potentially_suspicious", "no_relevant_event"]
    classification_trace: list[str] = Field(min_length=1)
    media_keys: list[str]

    def to_json_dict(self) -> dict:
        return self.model_dump(mode="json", exclude_none=True)


@lru_cache(maxsize=1)
def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


class RecordError(ValueError):
    pass


def validate_record(record: dict) -> None:
    """Raise RecordError unless the record satisfies shared/event.schema.json (+ the two cross-field rules)."""
    try:
        jsonschema.validate(record, load_schema(), cls=jsonschema.Draft202012Validator)
    except jsonschema.ValidationError as exc:
        raise RecordError(exc.message) from exc
    if record["t_end"] < record["t_start"]:
        raise RecordError("t_end before t_start")
    prefix = f"events/{record['event_id']}/"
    for key in record["media_keys"]:
        if not key.startswith(prefix):
            raise RecordError(f"media key {key} does not belong to this event")
