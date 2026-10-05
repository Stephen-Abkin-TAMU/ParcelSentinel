"""Vision providers behind one interface. AnthropicProvider is the default; StubProvider is for sim/tests."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Sequence
from typing import Protocol

from edge.capture.frames import Frame
from edge.config import VisionConfig
from edge.vision.prompt import SYSTEM_PROMPT, user_text
from edge.vision.schema import API_SCHEMA


class VisionProviderError(RuntimeError):
    pass


class VisionProvider(Protocol):
    name: str
    model: str

    def describe(self, frames: Sequence[Frame], context: dict) -> str: ...


class AnthropicProvider:
    """Claude via the official SDK, with a structured-output JSON schema and frames as base64 JPEGs."""

    name = "anthropic"

    def __init__(self, cfg: VisionConfig, client=None) -> None:
        self.cfg = cfg
        self.model = cfg.model
        if client is None:
            import anthropic  # optional dependency: pip install -e ".[vision]"

            key = cfg.api_key.get_secret_value() or None
            # max_retries=0: VisionClient owns the retry-once policy.
            client = anthropic.Anthropic(api_key=key, timeout=cfg.timeout_s, max_retries=0)
        self.client = client

    def build_request(self, frames: Sequence[Frame], context: dict) -> dict:
        content: list[dict] = []
        for f in frames:
            content.append({"type": "text", "text": f"Frame {f.index} (+{f.offset_s:.1f}s)"})
            data = base64.standard_b64encode(f.path.read_bytes()).decode("ascii")
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}})
        content.append({"type": "text", "text": user_text(context, len(frames))})
        return {
            "model": self.cfg.model,
            "max_tokens": self.cfg.max_tokens,
            "system": SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": content}],
            "output_config": {
                "effort": self.cfg.effort,
                "format": {"type": "json_schema", "schema": API_SCHEMA},
            },
        }

    def describe(self, frames: Sequence[Frame], context: dict) -> str:
        req = self.build_request(frames, context)
        if self.cfg.use_fallbacks:
            # Server-side refusal fallback: if this model declines, the API re-runs on a fallback model.
            resp = self.client.beta.messages.create(**req, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        else:
            resp = self.client.messages.create(**req)
        if resp.stop_reason == "refusal":
            raise VisionProviderError("model declined the request")
        if resp.stop_reason == "max_tokens":
            raise VisionProviderError("response hit max_tokens")
        texts = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
        if not texts:
            raise VisionProviderError("response had no text block")
        return texts[0]


class StubProvider:
    """Returns scripted actions. Can simulate failures and being offline (hosted model unreachable)."""

    name = "stub"
    model = "stub-v1"

    def __init__(
        self,
        actions: list[dict] | None = None,
        fail_first: int = 0,
        bad_json_first: int = 0,
        online: Callable[[], bool] = lambda: True,
    ) -> None:
        self.actions = actions or []
        self.fail_first = fail_first
        self.bad_json_first = bad_json_first
        self.online = online
        self.calls = 0

    def script(self, actions: list[dict]) -> None:
        self.actions = actions

    def describe(self, frames: Sequence[Frame], context: dict) -> str:
        self.calls += 1
        if not self.online():
            raise ConnectionError("vision provider unreachable (offline)")
        if self.calls <= self.fail_first:
            raise VisionProviderError("stub: scripted failure")
        if self.calls <= self.fail_first + self.bad_json_first:
            return "Sure! The person approaches the box."  # not JSON: must be rejected
        n = len(frames)
        actions = [a for a in self.actions if a["frame_index"] < max(n, 1)]
        return json.dumps({"actions": actions})


def build_provider(cfg: VisionConfig, online: Callable[[], bool] = lambda: True) -> VisionProvider:
    if cfg.provider == "stub":
        return StubProvider(online=online)
    return AnthropicProvider(cfg)
