"""Deterministic offline adapter for pipeline tests and demos — no network, no cost.

deployment.settings:
  failure_rate  – probability (0..1) of a retryable PROVIDER_UNAVAILABLE error per call
  latency_ms    – simulated latency
The answer letter is a hash of the prompt, so results are reproducible (~25% on 4-way MCQ).
"""

from __future__ import annotations

import asyncio
import hashlib
import random

from frontierlm.modules.inference.adapters.base import InferenceAdapter
from frontierlm.modules.inference.types import (
    ErrorCode,
    FinishReason,
    InferenceError,
    InferenceRequest,
    InferenceResponse,
    Usage,
)


class MockAdapter(InferenceAdapter):
    name = "mock"
    requires_api_key = False
    supports_images = True

    async def generate(self, request: InferenceRequest) -> InferenceResponse:
        settings = self.deployment.settings
        await asyncio.sleep(float(settings.get("latency_ms", 20)) / 1000)
        if random.random() < float(settings.get("failure_rate", 0.0)):
            raise InferenceError(ErrorCode.PROVIDER_UNAVAILABLE, "Simulated provider outage", status_code=503)
        prompt = "\n".join(m["content"] for m in request.messages)
        letter = "ABCD"[int(hashlib.sha256(prompt.encode()).hexdigest(), 16) % 4]
        return InferenceResponse(
            text=f"Answer: {letter}",
            finish_reason=FinishReason.STOP,
            usage=Usage(input_tokens=len(prompt) // 4, output_tokens=3),
            latency_ms=int(settings.get("latency_ms", 20)),
            provider_request_id=None,
            model_version="mock-1",
        )
