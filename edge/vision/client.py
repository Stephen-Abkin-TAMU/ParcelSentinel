"""VisionClient: call the provider, validate strictly, retry once, else mark observations unavailable."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from edge.capture.frames import Frame
from edge.state.model import Observation
from edge.vision.providers import VisionProvider
from edge.vision.schema import validate_response

log = logging.getLogger(__name__)


@dataclass
class VisionResult:
    status: str                      # ok | unavailable | skipped
    observations: list[Observation] = field(default_factory=list)
    attempts: int = 0
    error: str | None = None
    provider: str = ""
    model: str = ""

    @property
    def available(self) -> bool:
        return self.status == "ok"

    def summary(self) -> dict:
        return {"status": self.status, "provider": self.provider, "model": self.model,
                "attempts": self.attempts, "error": self.error}


class VisionClient:
    def __init__(self, provider: VisionProvider, retries: int = 1) -> None:
        self.provider = provider
        self.retries = retries

    def analyze(self, frames: Sequence[Frame], context: dict) -> VisionResult:
        base = {"provider": self.provider.name, "model": self.provider.model}
        if not frames:
            return VisionResult("skipped", error="no frames (camera clip unavailable)", **base)
        times = [f.t for f in frames]
        error = None
        for attempt in range(1, self.retries + 2):
            try:
                raw = self.provider.describe(frames, context)
                return VisionResult("ok", validate_response(raw, times), attempt, **base)
            except Exception as exc:  # any provider/network/schema failure counts as one attempt
                error = f"{type(exc).__name__}: {exc}"[:300]
                log.warning("vision attempt %d failed: %s", attempt, error)
        return VisionResult("unavailable", [], self.retries + 1, error, **base)
