"""Python side of the shared-schema contract. test/shared-schema.test.js runs the same samples in the Worker."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from edge.state.model import ACTION_LABELS, EVENT_CLASSES, KIND_VALUES
from edge.uplink.record import EventRecord, RecordError, load_schema, validate_record

SAMPLES = Path(__file__).resolve().parent.parent / "shared" / "samples"
VALID = sorted((SAMPLES / "valid").glob("*.json"))
INVALID = sorted((SAMPLES / "invalid").glob("*.json"))


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.name)
def test_valid_samples_accepted_by_schema_and_model(path):
    rec = json.loads(path.read_text())
    validate_record(rec)
    model = EventRecord.model_validate(rec)
    validate_record(model.to_json_dict())  # round-trip through the model stays valid


@pytest.mark.parametrize("path", INVALID, ids=lambda p: p.name)
def test_invalid_samples_rejected(path):
    rec = json.loads(path.read_text())
    with pytest.raises(RecordError):
        validate_record(rec)


def test_schema_vocabulary_matches_python_constants():
    schema = load_schema()
    assert schema["properties"]["event_class"]["enum"] == list(EVENT_CLASSES)
    assert schema["$defs"]["observation"]["properties"]["label"]["enum"] == list(ACTION_LABELS)
    assert set(schema["$defs"]["state_entry"]["properties"]["kind"]["enum"]) == set(KIND_VALUES)
    for rule in schema["$defs"]["state_entry"]["allOf"]:
        kind = rule["if"]["properties"]["kind"]["const"]
        assert set(rule["then"]["properties"]["value"]["enum"]) == KIND_VALUES[kind]


def test_model_rejects_unknown_fields():
    rec = json.loads(VALID[0].read_text())
    rec["pin"] = "1234"
    with pytest.raises(ValidationError):
        EventRecord.model_validate(rec)
