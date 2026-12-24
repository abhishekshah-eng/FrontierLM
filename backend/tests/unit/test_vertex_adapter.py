"""Vertex AI: OAuth refresh-token sign-in, token caching, URLs and the add-model connection."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from frontierlm.modules.inference.adapters import vertex
from frontierlm.modules.inference.adapters.vertex import VertexAIAdapter, model_url, parse_credentials
from frontierlm.modules.inference.types import DeploymentSpec, ErrorCode, InferenceError, InferenceRequest
from frontierlm.modules.registry import credentials
from frontierlm.modules.registry.providers import Connection, IntegrationCreate

CREDS = json.dumps(
    {"client_id": "abc.apps.googleusercontent.com", "client_secret": "s3cret", "refresh_token": "1//r"}
)
REQ = InferenceRequest(messages=[{"role": "user", "content": "2+2?"}], params={"max_output_tokens": 16})
OK = {"candidates": [{"content": {"parts": [{"text": "4"}]}, "finishReason": "STOP"}], "usageMetadata": {}}


def spec(model: str = "gemini-2.5-flash", **settings: Any) -> DeploymentSpec:
    return DeploymentSpec(
        "d1", "vertex_ai", model, None, None, None, 1, {"project_id": "my-proj", **settings}
    )


@pytest.fixture(autouse=True)
def fresh_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vertex, "TOKENS", vertex.TokenCache())


def test_urls() -> None:
    assert model_url("p", "us-central1", "gemini-2.5-pro") == (
        "https://us-central1-aiplatform.googleapis.com/v1/projects/p/locations/us-central1"
        "/publishers/google/models/gemini-2.5-pro:generateContent"
    )
    assert model_url("p", "global", "publishers/google/models/gemini-2.5-pro").startswith(
        "https://aiplatform.googleapis.com/v1/projects/p/locations/global/publishers/google/models/"
    )
    tuned = "projects/p/locations/us-central1/endpoints/123"
    assert model_url("x", "us-central1", tuned).endswith(f"/v1/{tuned}:generateContent")


def test_credentials_are_checked() -> None:
    assert parse_credentials(CREDS)["universe_domain"] == "googleapis.com"
    with pytest.raises(InferenceError, match="lack refresh_token"):
        parse_credentials(json.dumps({"client_id": "a", "client_secret": "b"}))
    with pytest.raises(InferenceError, match="not supported"):
        parse_credentials(json.dumps({"type": "service_account"}))
    with pytest.raises(InferenceError, match="project ID"):
        VertexAIAdapter(
            DeploymentSpec("d", "vertex_ai", "m", None, None, None, 1, {}), api_key=CREDS, http=None
        )  # type: ignore[arg-type]


async def test_signs_in_once_and_reuses_the_token() -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.host)
        if req.url.host == "oauth2.googleapis.com":
            form = parse_qs(req.content.decode())
            assert form["grant_type"] == ["refresh_token"] and form["refresh_token"] == ["1//r"]
            return httpx.Response(200, json={"access_token": "ya29.t", "expires_in": 3599})
        assert req.headers["authorization"] == "Bearer ya29.t"
        assert req.url.path.endswith(
            "/locations/europe-west4/publishers/google/models/gemini-2.5-flash:generateContent"
        )
        return httpx.Response(200, json=OK)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        a = VertexAIAdapter(spec(location="europe-west4"), api_key=CREDS, http=http)
        assert (await a.generate(REQ)).text == "4"
        assert (await a.generate(REQ)).text == "4"
    assert calls.count("oauth2.googleapis.com") == 1 and len(calls) == 3


async def test_expired_token_is_refreshed_once_on_401() -> None:
    tokens = iter(["old", "new"])

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host.startswith("oauth2"):
            return httpx.Response(200, json={"access_token": next(tokens), "expires_in": 3600})
        if req.headers["authorization"] == "Bearer old":
            return httpx.Response(401, json={"error": {"message": "expired"}})
        return httpx.Response(200, json=OK)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert (await VertexAIAdapter(spec(), api_key=CREDS, http=http).generate(REQ)).text == "4"


async def test_bad_refresh_token_is_an_auth_failure() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400, json={"error": "invalid_grant", "error_description": "Token has been expired or revoked."}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(InferenceError) as e:
            await VertexAIAdapter(spec(), api_key=CREDS, http=http).generate(REQ)
    assert e.value.code == ErrorCode.AUTH_FAILED and "revoked" in e.value.message


def test_connection_builds_credentials_and_hides_them() -> None:
    c = Connection(
        provider="vertex_ai",
        client_id="abc.apps.googleusercontent.com",
        client_secret="s3cret",
        refresh_token="1//r",
        project_id="my-proj",
        model_id="gemini-2.5-pro",
    )
    stored = json.loads(c.need_secret())
    assert stored == {
        "type": "authorized_user",
        "client_id": "abc.apps.googleusercontent.com",
        "client_secret": "s3cret",
        "refresh_token": "1//r",
    }
    assert c.deployment_settings() == {"project_id": "my-proj", "location": "us-central1"}
    h = credentials.hint(c.need_secret())
    assert "s3cret" not in h and "1//r" not in h and h.startswith("OAuth abc") and len(h) <= 20
    with pytest.raises(ValueError, match="project ID"):
        Connection(provider="vertex_ai", client_id="a")
    from frontierlm.core.errors import ValidationError

    with pytest.raises(ValidationError, match="refresh token"):
        Connection(provider="vertex_ai", client_id="a", client_secret="b", project_id="my-proj").need_secret()


def test_integration_needs_only_identifier_and_name() -> None:
    body = IntegrationCreate(
        provider="gemini",
        api_key="k",
        model_id="gemini-2.5-pro",
        display_name="Gemini 2.5 Pro",
        context_window=1048576,
    )
    assert not hasattr(body, "rate_limit_rpm") and not hasattr(body, "slug")
