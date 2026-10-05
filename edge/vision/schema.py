"""The vision response contract. The model must return exactly:

    {"actions": [{"label": "<one of ACTION_LABELS>", "frame_index": <int>}, ...]}

API_SCHEMA is sent to the provider as a structured-output constraint. validate_response() then
checks the full contract locally (including frame_index bounds) before anything is trusted.
"""

from __future__ import annotations

import json

import jsonschema

from edge.state.model import ACTION_LABELS, Observation


class VisionResponseError(ValueError):
    pass


API_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "enum": list(ACTION_LABELS)},
                    "frame_index": {"type": "integer"},
                },
                "required": ["label", "frame_index"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["actions"],
    "additionalProperties": False,
}


def _local_schema(n_frames: int) -> dict:
    schema = json.loads(json.dumps(API_SCHEMA))
    idx = schema["properties"]["actions"]["items"]["properties"]["frame_index"]
    idx["minimum"] = 0
    idx["maximum"] = max(n_frames - 1, 0)
    schema["properties"]["actions"]["maxItems"] = 4 * max(n_frames, 1)
    return schema


def validate_response(raw: str | dict, frame_times: list[float | None]) -> list[Observation]:
    """Parse + validate a provider response. Raises VisionResponseError on any violation."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError as exc:
        raise VisionResponseError(f"response is not JSON: {exc.msg}") from exc
    try:
        jsonschema.validate(data, _local_schema(len(frame_times)))
    except jsonschema.ValidationError as exc:
        raise VisionResponseError(f"response failed schema: {exc.message}") from exc
    actions = sorted(enumerate(data["actions"]), key=lambda p: (p[1]["frame_index"], p[0]))
    return [Observation(a["label"], a["frame_index"], frame_times[a["frame_index"]]) for _, a in actions]
