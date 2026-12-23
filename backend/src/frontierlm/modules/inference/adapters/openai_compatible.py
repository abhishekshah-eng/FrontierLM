"""OpenAI-compatible Chat Completions adapter.

Covers the GPU pathway (vLLM / SGLang servers expose this API) and any OpenAI-style provider.
"""

from __future__ import annotations

import time
from typing import Any, Literal

import httpx
from pydantic import Field

from frontierlm.modules.inference.adapters.base import (
    InferenceAdapter,
    ProviderOptions,
    classify_http_error,
    parse_retry_after,
)
from frontierlm.modules.inference.types import (
    ErrorCode,
    FinishReason,
    InferenceError,
    InferenceRequest,
    InferenceResponse,
    Usage,
)
from frontierlm.modules.registry.capabilities import ModelCapabilities


class OpenAICompatibleOptions(ProviderOptions):
    """``provider_options.openai_compatible`` — OpenAI-style / vLLM / SGLang settings."""

    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None
    presence_penalty: float | None = Field(None, ge=-2, le=2)
    frequency_penalty: float | None = Field(None, ge=-2, le=2)
    min_p: float | None = Field(None, ge=0, le=1, description="vLLM sampling extension")
    repetition_penalty: float | None = Field(None, gt=0, description="vLLM sampling extension")
    chat_template_kwargs: dict[str, Any] | None = Field(
        None, description='vLLM chat template args, e.g. {"enable_thinking": false} for Qwen3'
    )

    def capability_errors(self, caps: ModelCapabilities) -> list[str]:
        if caps.thinking == "none" and self.reasoning_effort:
            return ["this model has no reasoning mode; remove reasoning_effort"]
        return []


_FINISH = {
    "stop": FinishReason.STOP,
    "length": FinishReason.LENGTH,
    "content_filter": FinishReason.CONTENT_FILTER,
}


class OpenAICompatibleAdapter(InferenceAdapter):
    name = "openai_compatible"
    requires_api_key = False  # self-hosted vLLM often has no key
    options_model = OpenAICompatibleOptions

    def build_payload(self, request: InferenceRequest) -> dict[str, Any]:
        p = request.params
        payload: dict[str, Any] = {
            "model": self.deployment.provider_model_id,
            "messages": request.messages,
            "max_tokens": p.get("max_output_tokens", 1024),
            "n": 1,
        }
        for key in ("temperature", "top_p", "seed"):
            if p.get(key) is not None:
                payload[key] = p[key]
        if p.get("top_k") is not None:
            payload["top_k"] = p["top_k"]  # vLLM extension
        if p.get("stop_sequences"):
            payload["stop"] = p["stop_sequences"]
        payload.update({k: v for k, v in request.options.items() if v is not None})
        return payload

    async def generate(self, request: InferenceRequest) -> InferenceResponse:
        if not self.deployment.endpoint_url:
            raise InferenceError(ErrorCode.CONFIG_ERROR, "openai_compatible deployment needs endpoint_url")
        url = f"{self.deployment.endpoint_url.rstrip('/')}/chat/completions"
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        started = time.perf_counter()
        try:
            resp = await self.http.post(url, json=self.build_payload(request), headers=headers)
        except httpx.TimeoutException as exc:
            raise InferenceError(ErrorCode.TIMEOUT, f"Request timed out: {exc}") from exc
        except httpx.TransportError as exc:
            raise InferenceError(ErrorCode.NETWORK_ERROR, f"{type(exc).__name__}: {exc}") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        if resp.status_code != 200:
            try:
                msg = resp.json().get("error", {}).get("message") or resp.text[:500]
            except ValueError:
                msg = resp.text[:500]
            raise classify_http_error(
                resp.status_code, msg, parse_retry_after(resp.headers.get("retry-after"))
            )
        body = resp.json()
        choices = body.get("choices") or []
        if not choices:
            raise InferenceError(ErrorCode.EMPTY_RESPONSE, "No choices returned", raw=body)
        choice = choices[0]
        usage = body.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        return InferenceResponse(
            text=(choice.get("message") or {}).get("content") or "",
            finish_reason=_FINISH.get(choice.get("finish_reason") or "stop", FinishReason.OTHER),
            usage=Usage(
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                reasoning_tokens=details.get("reasoning_tokens"),
            ),
            latency_ms=latency_ms,
            provider_request_id=body.get("id"),
            model_version=body.get("model"),
            raw=body,
        )
