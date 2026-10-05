import json
from types import SimpleNamespace

import pytest

from edge.capture.frames import Frame
from edge.config import VisionConfig
from edge.vision.client import VisionClient
from edge.vision.prompt import SYSTEM_PROMPT
from edge.vision.providers import AnthropicProvider, StubProvider
from edge.vision.schema import API_SCHEMA, VisionResponseError, validate_response

TIMES = [100.0, 101.0, 102.0, 103.0]


@pytest.fixture
def frames(tmp_path) -> list[Frame]:
    out = []
    for i, t in enumerate(TIMES):
        p = tmp_path / f"frame_{i:02d}.jpg"
        p.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
        out.append(Frame(i, t, float(i), p))
    return out


def test_valid_response_parses_with_timestamps():
    raw = json.dumps({"actions": [{"label": "leave", "frame_index": 3}, {"label": "approach", "frame_index": 0}]})
    obs = validate_response(raw, TIMES)
    assert [(o.label, o.frame_index, o.t) for o in obs] == [("approach", 0, 100.0), ("leave", 3, 103.0)]


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps([{"label": "approach", "frame_index": 0}]),                  # bare list, not the contract
        json.dumps({"actions": [{"label": "thief", "frame_index": 0}]}),        # label outside vocabulary
        json.dumps({"actions": [{"label": "approach", "frame_index": 9}]}),     # frame out of range
        json.dumps({"actions": [{"label": "approach", "frame_index": -1}]}),
        json.dumps({"actions": [{"label": "approach"}]}),
        json.dumps({"actions": [{"label": "approach", "frame_index": 0, "why": "x"}]}),
        json.dumps({"actions": [], "verdict": "suspicious"}),
    ],
)
def test_invalid_responses_rejected(raw):
    with pytest.raises(VisionResponseError):
        validate_response(raw, TIMES)


def test_retry_once_then_success(frames):
    stub = StubProvider([{"label": "approach", "frame_index": 0}], bad_json_first=1)
    result = VisionClient(stub, retries=1).analyze(frames, {})
    assert result.status == "ok" and result.attempts == 2
    assert result.observations[0].label == "approach"


def test_two_failures_mark_unavailable(frames):
    stub = StubProvider([{"label": "approach", "frame_index": 0}], fail_first=1, bad_json_first=1)
    result = VisionClient(stub, retries=1).analyze(frames, {})
    assert result.status == "unavailable" and result.observations == [] and stub.calls == 2


def test_offline_is_unavailable(frames):
    result = VisionClient(StubProvider(online=lambda: False)).analyze(frames, {})
    assert result.status == "unavailable" and "offline" in result.error


def test_no_frames_is_skipped():
    result = VisionClient(StubProvider()).analyze([], {})
    assert result.status == "skipped"


def test_prompt_never_asks_for_judgement():
    lower = SYSTEM_PROMPT.lower()
    assert "thief" not in lower and "suspicious" not in lower
    assert "do not guess who a person is" in lower


class FakeMessages:
    def __init__(self, text, stop_reason="end_turn"):
        self.text, self.stop_reason, self.kwargs = text, stop_reason, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(stop_reason=self.stop_reason, content=[SimpleNamespace(type="text", text=self.text)])


def fake_client(text, stop_reason="end_turn"):
    msgs = FakeMessages(text, stop_reason)
    return SimpleNamespace(messages=msgs, beta=SimpleNamespace(messages=msgs)), msgs


def test_anthropic_request_shape(frames):
    client, msgs = fake_client(json.dumps({"actions": [{"label": "approach", "frame_index": 1}]}))
    provider = AnthropicProvider(VisionConfig(), client=client)
    result = VisionClient(provider).analyze(frames, {"before": {"package_present": True}, "after": {}})
    assert result.status == "ok"
    kw = msgs.kwargs
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"]["format"] == {"type": "json_schema", "schema": API_SCHEMA}
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    images = [b for b in kw["messages"][0]["content"] if b["type"] == "image"]
    assert len(images) == len(frames) and images[0]["source"]["media_type"] == "image/jpeg"
    assert "package present" in kw["messages"][0]["content"][-1]["text"]


def test_anthropic_refusal_counts_as_failure(frames):
    client, _ = fake_client("", stop_reason="refusal")
    result = VisionClient(AnthropicProvider(VisionConfig(), client=client)).analyze(frames, {})
    assert result.status == "unavailable"


def test_api_schema_has_no_numeric_constraints():
    # Structured outputs get the plain schema; bounds are enforced locally.
    assert "minimum" not in json.dumps(API_SCHEMA)
