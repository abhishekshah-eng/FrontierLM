"""Self-hosted (vLLM / OpenAI-compatible) servers: URL handling, model listing, engine detection,
connection tests and errors, against a fake server."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from frontierlm.core.errors import ValidationError
from frontierlm.modules.registry import providers, self_hosted
from frontierlm.modules.registry.providers import Connection

URL = "http://gpu-box:8000"


def vllm(require_key: str | None = None, models: list[dict[str, Any]] | None = None):
    """A fake vLLM server."""
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if require_key and req.headers.get("authorization") != f"Bearer {require_key}":
            return httpx.Response(401, json={"error": "Unauthorized"})
        path = req.url.path
        if path == "/v1/models":
            data = (
                models
                if models is not None
                else [{"id": "Qwen/Qwen3-8B", "object": "model", "owned_by": "vllm", "max_model_len": 32768}]
            )
            return httpx.Response(200, json={"object": "list", "data": data})
        if path == "/v1/chat/completions":
            body = json.loads(req.content)
            if body["model"] != "Qwen/Qwen3-8B":
                return httpx.Response(
                    404, json={"error": {"message": f"The model `{body['model']}` does not exist."}}
                )
            return httpx.Response(
                200,
                json={
                    "id": "c1",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "OK"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 2, "total_tokens": 14},
                },
            )
        if path == "/health":
            return httpx.Response(200)
        if path == "/version":
            return httpx.Response(200, json={"version": "0.11.0"})
        return httpx.Response(404)

    return handler, seen


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch):
    def use(handler: Any) -> None:
        monkeypatch.setattr(
            providers, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )

    return use


def conn(**kw: Any) -> Connection:
    return Connection.model_validate({"provider": "self_hosted", "endpoint_url": URL, **kw})


def test_urls_get_the_api_root_and_the_server_root() -> None:
    assert self_hosted.normalize_url("http://h:8000") == "http://h:8000/v1"
    assert self_hosted.normalize_url("http://h:8000/v1/") == "http://h:8000/v1"
    assert (
        self_hosted.normalize_url("https://x.trycloudflare.com/proxy/v1")
        == "https://x.trycloudflare.com/proxy/v1"
    )
    assert self_hosted.server_root("http://h:8000/v1") == "http://h:8000"


def test_developer_comes_from_the_model_id() -> None:
    assert self_hosted.developer_of("Qwen/Qwen3-8B") == "alibaba"
    assert self_hosted.developer_of("meta-llama/Llama-3.1-8B-Instruct") == "meta"
    assert self_hosted.developer_of("llama3.2:1b") == "meta"
    assert self_hosted.developer_of("acme/house-model") == "acme"
    assert self_hosted.developer_of("my-model") == "self-hosted"


def test_server_url_is_required_and_key_is_optional() -> None:
    with pytest.raises(ValueError):
        Connection.model_validate({"provider": "self_hosted"})
    assert conn().need_secret() == ""
    assert conn(api_key="s3cret").need_secret() == "s3cret"


def test_hardware_is_recorded_on_the_deployment() -> None:
    c = conn(engine="vLLM", gpu="NVIDIA T4", gpu_count="2", quantization="", gpu_hour_cost="0.35")
    assert c.deployment_settings() == {
        "engine": "vLLM",
        "gpu": "NVIDIA T4",
        "gpu_count": 2,
        "gpu_hour_cost": 0.35,
    }
    assert c.endpoint() == f"{URL}/v1"


async def test_lists_served_models_with_context_length(server: Any) -> None:
    handler, _ = vllm()
    server(handler)
    models = await providers.list_models(conn())
    assert models == [
        {
            "id": "Qwen/Qwen3-8B",
            "label": "Qwen/Qwen3-8B",
            "context_window": 32768,
            "description": "served by vllm",
        }
    ]


async def test_listing_explains_a_missing_key_and_a_wrong_path(server: Any) -> None:
    handler, _ = vllm(require_key="k")
    server(handler)
    with pytest.raises(ValidationError, match="rejected the API key"):
        await providers.list_models(conn())
    server(lambda req: httpx.Response(404))
    with pytest.raises(ValidationError, match="OpenAI-compatible"):
        await providers.list_models(conn())


async def test_listing_explains_localhost_inside_docker(server: Any) -> None:
    def refuse(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    server(refuse)
    with pytest.raises(ValidationError, match=r"host\.docker\.internal"):
        await providers.list_models(conn(endpoint_url="http://localhost:8000"))


async def test_connection_test_reports_the_engine_and_sends_the_key(server: Any) -> None:
    handler, seen = vllm(require_key="k")
    server(handler)
    out = await providers.test_connection(conn(api_key="k", model_id="Qwen/Qwen3-8B"))
    assert out["ok"] and out["reply"] == "OK" and out["input_tokens"] == 12
    assert out["server"] == {"engine": "vLLM", "version": "0.11.0", "healthy": True}
    assert all(r.headers["authorization"] == "Bearer k" for r in seen)


async def test_connection_test_without_a_key_sends_none(server: Any) -> None:
    handler, seen = vllm()
    server(handler)
    out = await providers.test_connection(conn(model_id="Qwen/Qwen3-8B"))
    assert out["ok"]
    assert not any("authorization" in r.headers for r in seen)


async def test_connection_test_explains_a_model_the_server_lacks(server: Any) -> None:
    handler, _ = vllm()
    server(handler)
    out = await providers.test_connection(conn(model_id="nope/model"))
    assert not out["ok"] and out["code"] == "MODEL_NOT_FOUND"
    assert "doesn't serve this model" in out["message"]


def test_engine_detection_for_other_servers() -> None:
    import asyncio

    def ollama(req: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(200, json={"version": "0.5.1"})
            if req.url.path == "/api/version"
            else httpx.Response(404)
        )

    async def run() -> dict[str, Any]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(ollama)) as http:
            return await self_hosted.server_info(http, "http://h:11434/v1", None)

    assert asyncio.run(run()) == {"engine": "Ollama", "version": "0.5.1", "healthy": None}
