"""Anthropic and Azure OpenAI adapters, the OpenAI token parameter, and provider request bodies."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from frontierlm.modules.inference.adapters.anthropic import AnthropicAdapter, build_payload
from frontierlm.modules.inference.adapters.openai_compatible import (
    AzureOpenAIAdapter,
    OpenAICompatibleAdapter,
)
from frontierlm.modules.inference.types import DeploymentSpec, ErrorCode, InferenceError, InferenceRequest
from frontierlm.modules.registry import credentials
from frontierlm.modules.registry.providers import Connection, IntegrationCreate, catalog

REQ = InferenceRequest(
    messages=[{"role": "system", "content": "Be brief."}, {"role": "user", "content": "2+2?"}],
    params={"temperature": 0.0, "max_output_tokens": 64},
)


def spec(adapter: str, model: str, url: str | None = None, **settings: Any) -> DeploymentSpec:
    return DeploymentSpec("d1", adapter, model, url, None, None, 1, settings)


def client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_anthropic_payload_moves_system_out_of_messages() -> None:
    p = build_payload("claude-x", REQ)
    assert p["system"] == "Be brief."
    assert p["messages"] == [{"role": "user", "content": "2+2?"}]
    assert p["max_tokens"] == 64 and p["temperature"] == 0.0


async def test_anthropic_generate_and_headers() -> None:
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["headers"] = str(req.url), req.headers
        return httpx.Response(
            200,
            json={
                "id": "msg_1",
                "model": "claude-x-2025",
                "content": [{"type": "thinking", "thinking": "…"}, {"type": "text", "text": "4"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 10, "output_tokens": 1},
            },
        )

    out = await AnthropicAdapter(spec("anthropic", "claude-x"), api_key="k", http=client(handler)).generate(
        REQ
    )
    assert out.text == "4" and out.usage.output_tokens == 1 and out.model_version == "claude-x-2025"
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "k" and seen["headers"]["anthropic-version"]


async def test_anthropic_bad_key_is_auth_failed() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid x-api-key"}})

    with pytest.raises(InferenceError) as exc:
        await AnthropicAdapter(spec("anthropic", "c"), api_key="bad", http=client(handler)).generate(REQ)
    assert exc.value.code == ErrorCode.AUTH_FAILED


async def test_azure_url_header_and_payload() -> None:
    seen: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["headers"], seen["body"] = str(req.url), req.headers, json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "4"}, "finish_reason": "stop"}]})

    s = spec("azure_openai", "my gpt", "https://res.openai.azure.com/", api_version="2024-10-21")
    out = await AzureOpenAIAdapter(s, api_key="az", http=client(handler)).generate(REQ)
    assert out.text == "4"
    assert seen["url"] == (
        "https://res.openai.azure.com/openai/deployments/my%20gpt/chat/completions?api-version=2024-10-21"
    )
    assert seen["headers"]["api-key"] == "az" and "authorization" not in seen["headers"]
    assert "model" not in seen["body"] and seen["body"]["max_completion_tokens"] == 64


def test_openai_token_param_from_settings() -> None:
    plain = OpenAICompatibleAdapter(
        spec("openai_compatible", "m", "http://x"), api_key=None, http=client(None)
    )
    assert "max_tokens" in plain.build_payload(REQ)
    official = OpenAICompatibleAdapter(
        spec("openai_compatible", "m", "http://x", max_tokens_param="max_completion_tokens"),
        api_key="k",
        http=client(None),
    )
    body = official.build_payload(REQ)
    assert body["max_completion_tokens"] == 64 and "max_tokens" not in body


def test_connection_rules() -> None:
    c = Connection(provider="openai", api_key="sk-abc", model_id="gpt-x", endpoint_url=" ")
    assert c.endpoint() == "https://api.openai.com/v1"
    assert c.deployment_settings()["max_tokens_param"] == "max_completion_tokens"
    with pytest.raises(ValueError, match="endpoint"):
        Connection(provider="azure_openai", api_key="k", model_id="d")
    with pytest.raises(ValueError, match="http"):
        Connection(provider="openai", api_key="k", endpoint_url="ftp://x")
    with pytest.raises(ValueError, match="model identifier"):
        IntegrationCreate(provider="gemini", api_key="k", display_name="G")
    assert repr(c.api_key) == "SecretStr('**********')"  # never logged


def test_catalog_and_hints() -> None:
    ids = [p["id"] for p in catalog()]
    assert ids == ["gemini", "vertex_ai", "openai", "anthropic", "azure_openai", "self_hosted"]
    assert credentials.hint("sk-1234567890abcd") == "••••abcd"
    assert credentials.hint("short") == "••••"
    assert credentials.is_stored("cred:123") and not credentials.is_stored("GEMINI_API_KEY")
