"""Google Gemini API adapter (generativelanguage.googleapis.com, REST v1beta)."""

from __future__ import annotations

import base64
import time
from typing import Any, Literal

import httpx
from pydantic import Field, model_validator

from frontierlm.core.config import get_settings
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


class GeminiOptions(ProviderOptions):
    """``provider_options.gemini`` — Gemini-specific generation settings."""

    thinking_budget: int | None = Field(
        None, ge=-1, description="Gemini 2.5: reasoning tokens. 0 = off, -1 = dynamic, >0 = budget"
    )
    thinking_level: Literal["minimal", "low", "medium", "high"] | None = Field(
        None, description="Gemini 3: reasoning level (instead of a budget)"
    )
    include_thoughts: bool = Field(False, description="Return thought summaries (not scored)")
    response_mime_type: str | None = Field(None, description="e.g. application/json")
    safety_settings: list[dict[str, str]] | None = Field(
        None, description="[{category: HARM_CATEGORY_..., threshold: BLOCK_NONE}]"
    )

    @model_validator(mode="after")
    def _one_thinking_control(self) -> GeminiOptions:
        if self.thinking_budget is not None and self.thinking_level is not None:
            raise ValueError("set either thinking_budget or thinking_level, not both")
        return self

    def capability_errors(self, caps: ModelCapabilities) -> list[str]:
        errors: list[str] = []
        wants_thinking = self.thinking_level is not None or self.thinking_budget not in (None, 0)
        if caps.thinking == "none" and (wants_thinking or self.thinking_budget == 0 or self.include_thoughts):
            errors.append("this model has no thinking mode; remove the thinking options")
        if caps.thinking == "required" and self.thinking_budget == 0:
            errors.append("thinking cannot be disabled on this model (thinking_budget: 0 is not allowed)")
        if self.thinking_budget is not None and caps.thinking_control == "level":
            errors.append("this model is controlled by thinking_level, not thinking_budget")
        if self.thinking_level is not None and caps.thinking_control == "budget":
            errors.append("this model is controlled by thinking_budget, not thinking_level")
        if caps.thinking_budget_range and self.thinking_budget is not None and self.thinking_budget > 0:
            lo, hi = caps.thinking_budget_range
            if not lo <= self.thinking_budget <= hi:
                errors.append(f"thinking_budget must be between {lo} and {hi} (or -1 for dynamic)")
        if caps.thinking_levels and self.thinking_level and self.thinking_level not in caps.thinking_levels:
            errors.append(f"thinking_level must be one of {caps.thinking_levels}")
        return errors


_FINISH = {
    "STOP": FinishReason.STOP,
    "MAX_TOKENS": FinishReason.LENGTH,
    "SAFETY": FinishReason.CONTENT_FILTER,
    "RECITATION": FinishReason.CONTENT_FILTER,
    "BLOCKLIST": FinishReason.CONTENT_FILTER,
    "PROHIBITED_CONTENT": FinishReason.CONTENT_FILTER,
    "SPII": FinishReason.CONTENT_FILTER,
}


def build_payload(request: InferenceRequest) -> dict[str, Any]:
    system = [m["content"] for m in request.messages if m["role"] == "system"]
    contents: list[dict[str, Any]] = [
        {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
        for m in request.messages
        if m["role"] != "system"
    ]
    if request.images:
        # Image(s) first, then the instruction, in the final user turn (Gemini's recommended order).
        last = next(c for c in reversed(contents) if c["role"] == "user")
        last["parts"] = [
            {"inlineData": {"mimeType": img.mime, "data": base64.b64encode(img.data).decode("ascii")}}
            for img in request.images
        ] + last["parts"]
    p = request.params
    gen: dict[str, Any] = {"maxOutputTokens": p.get("max_output_tokens", 1024), "candidateCount": 1}
    for src, dst in (("temperature", "temperature"), ("top_p", "topP"), ("top_k", "topK"), ("seed", "seed")):
        if p.get(src) is not None:
            gen[dst] = p[src]
    if p.get("stop_sequences"):
        gen["stopSequences"] = p["stop_sequences"]

    opts = request.options
    thinking: dict[str, Any] = {}
    budget = opts.get("thinking_budget", p.get("thinking_budget"))  # params: legacy (pre-YAML) configs
    if budget is not None:
        thinking["thinkingBudget"] = budget
    if opts.get("thinking_level"):
        thinking["thinkingLevel"] = opts["thinking_level"]
    if opts.get("include_thoughts"):
        thinking["includeThoughts"] = True
    if thinking:
        gen["thinkingConfig"] = thinking
    if opts.get("response_mime_type"):
        gen["responseMimeType"] = opts["response_mime_type"]

    payload: dict[str, Any] = {"contents": contents, "generationConfig": gen}
    if opts.get("safety_settings"):
        payload["safetySettings"] = opts["safety_settings"]
    if system:
        payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
    return payload


def parse_response(body: dict[str, Any], latency_ms: int) -> InferenceResponse:
    usage_md = body.get("usageMetadata") or {}
    usage = Usage(
        input_tokens=usage_md.get("promptTokenCount"),
        output_tokens=usage_md.get("candidatesTokenCount"),
        reasoning_tokens=usage_md.get("thoughtsTokenCount"),
    )
    candidates = body.get("candidates") or []
    if not candidates:
        block = (body.get("promptFeedback") or {}).get("blockReason")
        if block:  # the prompt itself was blocked — record as the model's (non-)answer
            return InferenceResponse(
                text="",
                finish_reason=FinishReason.CONTENT_FILTER,
                usage=usage,
                latency_ms=latency_ms,
                provider_request_id=body.get("responseId"),
                model_version=body.get("modelVersion"),
                raw=body,
            )
        raise InferenceError(ErrorCode.EMPTY_RESPONSE, "Gemini returned no candidates", raw=body)

    cand = candidates[0]
    parts = (cand.get("content") or {}).get("parts") or []
    text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
    finish = _FINISH.get(cand.get("finishReason", "STOP"), FinishReason.OTHER)
    return InferenceResponse(
        text=text,
        finish_reason=finish,
        usage=usage,
        latency_ms=latency_ms,
        provider_request_id=body.get("responseId"),
        model_version=body.get("modelVersion"),
        raw=body,
    )


def classify_gemini_error(resp: httpx.Response) -> InferenceError:
    try:
        err = resp.json().get("error", {})
    except ValueError:
        err = {}
    message = err.get("message") or resp.text[:500] or resp.reason_phrase
    retry_after = parse_retry_after(resp.headers.get("retry-after"))
    daily_quota = False
    for detail in err.get("details") or []:
        dtype = detail.get("@type", "")
        if dtype.endswith("RetryInfo"):
            retry_after = parse_retry_after(detail.get("retryDelay")) or retry_after
        if dtype.endswith("QuotaFailure"):
            for v in detail.get("violations") or []:
                quota_id = (v.get("quotaId") or "") + (v.get("quotaMetric") or "")
                if "PerDay" in quota_id or "per_day" in quota_id.lower():
                    daily_quota = True
    if resp.status_code == 429 and daily_quota:
        return InferenceError(ErrorCode.QUOTA_EXHAUSTED, message, status_code=429, retry_after=retry_after)
    return classify_http_error(resp.status_code, message, retry_after)


class GeminiAdapter(InferenceAdapter):
    name = "gemini"
    options_model = GeminiOptions
    supports_images = True

    async def generate(self, request: InferenceRequest) -> InferenceResponse:
        base = (self.deployment.endpoint_url or get_settings().gemini_base_url).rstrip("/")
        url = f"{base}/models/{self.deployment.provider_model_id}:generateContent"
        headers = {"x-goog-api-key": self.api_key or "", "content-type": "application/json"}
        started = time.perf_counter()
        try:
            resp = await self.http.post(url, json=build_payload(request), headers=headers)
        except httpx.TimeoutException as exc:
            raise InferenceError(ErrorCode.TIMEOUT, f"Request timed out: {exc}") from exc
        except httpx.TransportError as exc:
            raise InferenceError(ErrorCode.NETWORK_ERROR, f"{type(exc).__name__}: {exc}") from exc
        latency_ms = int((time.perf_counter() - started) * 1000)
        if resp.status_code != 200:
            raise classify_gemini_error(resp)
        return parse_response(resp.json(), latency_ms)
