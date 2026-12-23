"""Google Gemini API adapter (generativelanguage.googleapis.com, REST v1beta)."""

from __future__ import annotations

import time
from typing import Any

import httpx

from frontierlm.core.config import get_settings
from frontierlm.modules.inference.adapters.base import (
    InferenceAdapter,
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
    contents = [
        {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
        for m in request.messages
        if m["role"] != "system"
    ]
    p = request.params
    gen: dict[str, Any] = {"maxOutputTokens": p.get("max_output_tokens", 1024), "candidateCount": 1}
    for src, dst in (("temperature", "temperature"), ("top_p", "topP"), ("top_k", "topK"), ("seed", "seed")):
        if p.get(src) is not None:
            gen[dst] = p[src]
    if p.get("stop_sequences"):
        gen["stopSequences"] = p["stop_sequences"]
    if p.get("thinking_budget") is not None:
        gen["thinkingConfig"] = {"thinkingBudget": p["thinking_budget"]}

    payload: dict[str, Any] = {"contents": contents, "generationConfig": gen}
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
