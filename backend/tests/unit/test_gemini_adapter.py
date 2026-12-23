import httpx
import pytest

from frontierlm.modules.inference.adapters.gemini import GeminiAdapter, build_payload, parse_response
from frontierlm.modules.inference.types import (
    DeploymentSpec,
    ErrorCode,
    FinishReason,
    InferenceError,
    InferenceRequest,
)

SPEC = DeploymentSpec(
    id="d1",
    adapter="gemini",
    provider_model_id="gemini-2.5-flash",
    endpoint_url="https://gemini.test/v1beta",
    credential_ref="GEMINI_API_KEY",
    rate_limit_rpm=None,
    max_concurrency=1,
    settings={},
)
REQ = InferenceRequest(
    messages=[{"role": "system", "content": "Be brief."}, {"role": "user", "content": "2+2?"}],
    params={"temperature": 0.0, "max_output_tokens": 64, "top_p": None},
    options={"thinking_budget": 0},
)


def _adapter(handler) -> GeminiAdapter:
    return GeminiAdapter(SPEC, api_key="k", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_build_payload_maps_roles_and_params() -> None:
    p = build_payload(REQ)
    assert p["systemInstruction"] == {"parts": [{"text": "Be brief."}]}
    assert p["contents"] == [{"role": "user", "parts": [{"text": "2+2?"}]}]
    gen = p["generationConfig"]
    assert gen["temperature"] == 0.0 and gen["maxOutputTokens"] == 64
    assert gen["thinkingConfig"] == {"thinkingBudget": 0}
    assert "topP" not in gen


def test_build_payload_maps_provider_options() -> None:
    req = InferenceRequest(
        messages=[{"role": "user", "content": "hi"}],
        params={"max_output_tokens": 32},
        options={
            "thinking_level": "high",
            "include_thoughts": True,
            "response_mime_type": "application/json",
        },
    )
    gen = build_payload(req)["generationConfig"]
    assert gen["thinkingConfig"] == {"thinkingLevel": "high", "includeThoughts": True}
    assert gen["responseMimeType"] == "application/json"


def test_build_payload_supports_legacy_thinking_budget_in_params() -> None:
    req = InferenceRequest(messages=[{"role": "user", "content": "hi"}], params={"thinking_budget": 512})
    assert build_payload(req)["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 512}


def test_parse_response_skips_thought_parts_and_reads_usage() -> None:
    body = {
        "candidates": [
            {
                "content": {"parts": [{"text": "thinking...", "thought": True}, {"text": "Answer: B"}]},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3, "thoughtsTokenCount": 7},
        "modelVersion": "gemini-2.5-flash",
        "responseId": "r1",
    }
    r = parse_response(body, 120)
    assert r.text == "Answer: B"
    assert r.finish_reason == FinishReason.STOP
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.reasoning_tokens) == (10, 3, 7)


async def test_generate_success_sends_key_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "k"
        assert request.url.path.endswith("/models/gemini-2.5-flash:generateContent")
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "A"}]}, "finishReason": "MAX_TOKENS"}]}
        )

    r = await _adapter(handler).generate(REQ)
    assert r.text == "A" and r.finish_reason == FinishReason.LENGTH


@pytest.mark.parametrize(
    ("status", "body", "code", "retry_after"),
    [
        (
            429,
            {
                "error": {
                    "message": "rate",
                    "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "17s"}],
                }
            },
            ErrorCode.RATE_LIMITED,
            17.0,
        ),
        (
            429,
            {
                "error": {
                    "message": "quota",
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                            "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}],
                        }
                    ],
                }
            },
            ErrorCode.QUOTA_EXHAUSTED,
            None,
        ),
        (
            400,
            {"error": {"message": "API key not valid. Please pass a valid API key."}},
            ErrorCode.AUTH_FAILED,
            None,
        ),
        (404, {"error": {"message": "models/x is not found"}}, ErrorCode.MODEL_NOT_FOUND, None),
        (503, {"error": {"message": "overloaded"}}, ErrorCode.PROVIDER_UNAVAILABLE, None),
    ],
)
async def test_error_classification(status, body, code, retry_after) -> None:
    with pytest.raises(InferenceError) as exc:
        await _adapter(lambda _: httpx.Response(status, json=body)).generate(REQ)
    assert exc.value.code == code
    assert exc.value.retry_after == retry_after


async def test_timeout_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(InferenceError) as exc:
        await _adapter(handler).generate(REQ)
    assert exc.value.code == ErrorCode.TIMEOUT and exc.value.retryable


def test_missing_key_is_config_error() -> None:
    with pytest.raises(InferenceError) as exc:
        GeminiAdapter(SPEC, api_key=None, http=httpx.AsyncClient())
    assert exc.value.code == ErrorCode.CONFIG_ERROR and exc.value.run_fatal
