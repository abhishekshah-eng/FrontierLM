"""Provider integrations: the catalog the "Add model" screen shows, a connection test that sends
one tiny request with unsaved settings, the models an API key can use, and saving a model with
its deployment (and encrypted key) in one step.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ValidationError
from frontierlm.modules.inference.adapters import ADAPTERS
from frontierlm.modules.inference.adapters.anthropic import API_VERSION as ANTHROPIC_VERSION
from frontierlm.modules.inference.adapters.anthropic import DEFAULT_BASE_URL as ANTHROPIC_URL
from frontierlm.modules.inference.adapters.openai_compatible import AZURE_DEFAULT_API_VERSION
from frontierlm.modules.inference.adapters.vertex import (
    DEFAULT_LOCATION,
    TOKENS,
    api_host,
    parse_credentials,
)
from frontierlm.modules.inference.types import DeploymentSpec, InferenceError, InferenceRequest
from frontierlm.modules.registry import credentials, self_hosted
from frontierlm.modules.registry.capabilities import ModelCapabilities
from frontierlm.modules.registry.models import Deployment, Model, ModelType, Pathway

ProviderId = Literal["gemini", "vertex_ai", "openai", "anthropic", "azure_openai", "self_hosted"]
OPENAI_URL = "https://api.openai.com/v1"
TEST_PROMPT = "Reply with the single word: OK"


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    kind: Literal["text", "secret", "url", "select", "textarea", "choice", "number"] = "text"
    required: bool = False
    placeholder: str = ""
    help: str = ""
    default: str | None = None
    options: tuple[str, ...] = ()  # for kind 'choice'
    group: str = ""  # fields with a group are shown together under that heading


@dataclass(frozen=True)
class Provider:
    id: ProviderId
    name: str
    vendor: str  # Model.provider ('google', 'openai', 'anthropic', 'azure')
    adapter: str
    description: str
    docs_url: str
    key_url: str
    lists_models: bool
    fields: list[FieldSpec] = field(default_factory=list)


_KEY = FieldSpec("api_key", "API key", "secret", True)

PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in [
        Provider(
            "gemini",
            "Google Gemini",
            "google",
            "gemini",
            "Gemini models through the Gemini API (Google AI Studio).",
            "https://ai.google.dev/gemini-api/docs",
            "https://aistudio.google.com/apikey",
            True,
            [
                FieldSpec(**{**_KEY.__dict__, "placeholder": "AIza…"}),
                FieldSpec("model_id", "Model", "select", True, "gemini-2.5-flash"),
            ],
        ),
        Provider(
            "vertex_ai",
            "Vertex AI",
            "google",
            "vertex_ai",
            "Gemini models in your Google Cloud project, signed in with OAuth user credentials.",
            "https://cloud.google.com/vertex-ai/generative-ai/docs/model-reference/inference",
            "https://console.cloud.google.com/apis/credentials",
            True,
            [
                FieldSpec("client_id", "Client ID", required=True, placeholder="…apps.googleusercontent.com"),
                FieldSpec("client_secret", "Client secret", "secret", True, "GOCSPX-…"),
                FieldSpec("refresh_token", "Refresh token", "secret", True, "1//…"),
                FieldSpec("project_id", "Project ID", required=True, placeholder="my-gcp-project"),
                FieldSpec(
                    "location",
                    "Region",
                    placeholder=DEFAULT_LOCATION,
                    help="Where the model runs, e.g. us-central1, europe-west4 or global.",
                    default=DEFAULT_LOCATION,
                ),
                FieldSpec("model_id", "Model", "select", True, "gemini-2.5-flash"),
            ],
        ),
        Provider(
            "openai",
            "OpenAI",
            "openai",
            "openai_compatible",
            "GPT and o-series models through the OpenAI API.",
            "https://platform.openai.com/docs/api-reference/chat",
            "https://platform.openai.com/api-keys",
            True,
            [
                FieldSpec(**{**_KEY.__dict__, "placeholder": "sk-…"}),
                FieldSpec("model_id", "Model", "select", True, "gpt-4.1"),
                FieldSpec("organization", "Organization ID", placeholder="org-…", help="Optional"),
                FieldSpec(
                    "endpoint_url",
                    "Base URL",
                    "url",
                    placeholder=OPENAI_URL,
                    help="Optional. Change only for a proxy or an OpenAI-compatible server.",
                ),
            ],
        ),
        Provider(
            "anthropic",
            "Anthropic Claude",
            "anthropic",
            "anthropic",
            "Claude models through the Anthropic Messages API.",
            "https://docs.anthropic.com/en/api/messages",
            "https://console.anthropic.com/settings/keys",
            True,
            [
                FieldSpec(**{**_KEY.__dict__, "placeholder": "sk-ant-…"}),
                FieldSpec("model_id", "Model", "select", True, "claude-sonnet-4-5"),
            ],
        ),
        Provider(
            "azure_openai",
            "Azure OpenAI",
            "azure",
            "azure_openai",
            "OpenAI models deployed in your Azure OpenAI resource.",
            "https://learn.microsoft.com/azure/ai-services/openai/reference",
            "https://portal.azure.com/#view/Microsoft_Azure_ProjectOxford/CognitiveServicesHub/~/OpenAI",
            False,
            [
                FieldSpec(
                    "endpoint_url",
                    "Endpoint",
                    "url",
                    True,
                    "https://<resource>.openai.azure.com",
                    "Keys and Endpoint page of your Azure OpenAI resource.",
                ),
                _KEY,
                FieldSpec(
                    "model_id",
                    "Deployment name",
                    required=True,
                    placeholder="gpt-4o-prod",
                    help="The name you gave the deployment in Azure, not the model name.",
                ),
                FieldSpec("api_version", "API version", default=AZURE_DEFAULT_API_VERSION),
            ],
        ),
        Provider(
            "self_hosted",
            "Self-hosted (vLLM)",
            "self-hosted",
            "openai_compatible",
            "A model you serve on your own GPUs with vLLM, SGLang, TGI, Ollama or any "
            "OpenAI-compatible server. Give its URL; FrontierLM benchmarks it like any API.",
            "https://docs.vllm.ai/en/latest/serving/openai_compatible_server.html",
            "https://docs.vllm.ai/en/latest/serving/openai_compatible_server.html#api-key",
            True,
            [
                FieldSpec(
                    "endpoint_url",
                    "Server URL",
                    "url",
                    True,
                    "http://10.0.0.5:8000",
                    "Where the server listens; /v1 is added if missing. For a server on this "
                    "machine use host.docker.internal, not localhost.",
                ),
                FieldSpec(
                    "api_key",
                    "API key",
                    "secret",
                    False,
                    "the value of --api-key",
                    "Only if the server was started with an API key.",
                ),
                FieldSpec("model_id", "Model", "select", True, "Qwen/Qwen3-8B"),
                FieldSpec(
                    "engine",
                    "Engine",
                    "choice",
                    placeholder="Detected when you test",
                    options=tuple(self_hosted.ENGINES),
                    group="Hardware (optional)",
                ),
                FieldSpec("gpu", "GPU", placeholder="NVIDIA H100 80GB", group="Hardware (optional)"),
                FieldSpec("gpu_count", "GPU count", "number", placeholder="1", group="Hardware (optional)"),
                FieldSpec(
                    "quantization",
                    "Precision / quantization",
                    placeholder="bf16, fp8, awq…",
                    group="Hardware (optional)",
                ),
                FieldSpec(
                    "gpu_hour_cost",
                    "Cost per GPU-hour (USD)",
                    "number",
                    placeholder="2.50",
                    help="For reports; tokens on your own GPUs have no per-token price.",
                    group="Hardware (optional)",
                ),
            ],
        ),
    ]
}


# ---- request bodies -------------------------------------------------------------------------------
class Connection(BaseModel):
    """Everything needed to reach one model. The key is either typed in (``api_key``) or read from
    an environment variable (``credential_env``)."""

    provider: ProviderId
    api_key: SecretStr | None = None
    credential_env: str | None = Field(None, pattern=r"^[A-Z][A-Z0-9_]*$", max_length=100)
    model_id: str = Field("", max_length=200)
    endpoint_url: str | None = Field(None, max_length=500)
    api_version: str | None = Field(None, max_length=40, pattern=r"^[0-9a-z\-.]+$")
    organization: str | None = Field(None, max_length=100)
    # Vertex AI (OAuth user credentials + where to run)
    client_id: str | None = Field(None, max_length=300)
    client_secret: SecretStr | None = None
    refresh_token: SecretStr | None = None
    project_id: str | None = Field(None, max_length=100, pattern=r"^[a-z][a-z0-9\-]{3,61}[a-z0-9]$")
    location: str | None = Field(None, max_length=40, pattern=r"^[a-z0-9\-]+$")
    # Self-hosted: what the server runs on (shown and recorded, not used to connect)
    engine: str | None = Field(None, max_length=40)
    gpu: str | None = Field(None, max_length=100)
    gpu_count: int | None = Field(None, ge=1, le=1024)
    quantization: str | None = Field(None, max_length=40)
    gpu_hour_cost: float | None = Field(None, ge=0, le=10_000)

    @field_validator(
        "endpoint_url",
        "organization",
        "credential_env",
        "client_id",
        "project_id",
        "location",
        "engine",
        "gpu",
        "quantization",
        "gpu_count",
        "gpu_hour_cost",
        mode="before",
    )
    @classmethod
    def _blank(cls, v: Any) -> Any:
        return (v.strip() or None) if isinstance(v, str) else v

    @field_validator("endpoint_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        if v and not re.match(r"^https?://[^\s/]+", v):
            raise ValueError("must be an http(s) URL")
        return v.rstrip("/") if v else v

    @model_validator(mode="after")
    def _key(self) -> Connection:
        if self.provider == "azure_openai" and not self.endpoint_url:
            raise ValueError("Azure OpenAI needs the resource endpoint")
        if self.provider == "vertex_ai" and not self.project_id:
            raise ValueError("Vertex AI needs the Google Cloud project ID")
        if self.provider == "self_hosted" and not self.endpoint_url:
            raise ValueError("enter the server URL")
        return self

    def typed_secret(self) -> str | None:
        """The secret entered on the form (for Vertex AI: the three OAuth values as one JSON)."""
        if self.provider == "vertex_ai":
            parts = {
                "client_id": (self.client_id or "").strip(),
                "client_secret": self.client_secret.get_secret_value().strip() if self.client_secret else "",
                "refresh_token": self.refresh_token.get_secret_value().strip() if self.refresh_token else "",
            }
            if not any(parts.values()):
                return None
            missing = [k.replace("_", " ") for k, v in parts.items() if not v]
            if missing:
                raise ValidationError(
                    "enter the " + (" and ".join(missing) if len(missing) < 3 else ", ".join(missing))
                )
            return json.dumps({"type": "authorized_user", **parts})
        if self.api_key and self.api_key.get_secret_value().strip():
            return self.api_key.get_secret_value().strip()
        return None

    def secret(self) -> str | None:
        if typed := self.typed_secret():
            return typed
        if self.api_key and self.api_key.get_secret_value().strip():
            return self.api_key.get_secret_value().strip()
        if self.credential_env:
            return get_settings().resolve_secret(self.credential_env)
        return None

    def need_secret(self) -> str:
        key = self.secret()
        if not key and self.provider == "self_hosted":
            return ""  # many self-hosted servers take no key
        if not key:
            raise ValidationError(
                f"environment variable {self.credential_env} is not set"
                if self.credential_env and not self.typed_secret()
                else "enter the client ID, client secret and refresh token"
                if self.provider == "vertex_ai"
                else "enter an API key"
            )
        return key

    def deployment_settings(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.provider == "azure_openai":
            out["api_version"] = self.api_version or AZURE_DEFAULT_API_VERSION
        if self.provider == "vertex_ai":
            out["project_id"] = self.project_id
            out["location"] = self.location or DEFAULT_LOCATION
        if self.provider == "openai":
            out["max_tokens_param"] = "max_completion_tokens"
            if self.organization:
                out["organization"] = self.organization
        if self.provider == "self_hosted":
            hardware = {
                "engine": self.engine,
                "gpu": self.gpu,
                "gpu_count": self.gpu_count,
                "quantization": self.quantization,
                "gpu_hour_cost": self.gpu_hour_cost,
            }
            out |= {k: v for k, v in hardware.items() if v not in (None, "")}
        return out

    def endpoint(self) -> str | None:
        if self.provider == "openai":
            return self.endpoint_url or OPENAI_URL
        if self.provider == "self_hosted" and self.endpoint_url:
            return self_hosted.normalize_url(self.endpoint_url)
        return self.endpoint_url

    def spec(self) -> DeploymentSpec:
        return DeploymentSpec(
            id="connection-test",
            adapter=PROVIDERS[self.provider].adapter,
            provider_model_id=self.model_id.strip(),
            endpoint_url=self.endpoint(),
            credential_ref=None,
            rate_limit_rpm=None,
            max_concurrency=1,
            settings=self.deployment_settings(),
        )


class IntegrationCreate(Connection):
    """Saving a model: the connection, the model's full id (``model_id``) and a display name.
    Rate limits and concurrency use defaults and are tuned later on the deployment."""

    display_name: str = Field(min_length=1, max_length=200)
    family: str | None = Field(None, max_length=100)
    description: str = Field("", max_length=2000)
    context_window: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def _model(self) -> IntegrationCreate:
        if not self.model_id.strip():
            raise ValueError(
                "enter the model identifier"
                if self.provider != "azure_openai"
                else "enter the deployment name"
            )
        return self


# ---- operations -----------------------------------------------------------------------------------
def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10), follow_redirects=False)


async def test_connection(conn: Connection) -> dict[str, Any]:
    """Send one tiny request with these settings; nothing is saved."""
    if not conn.model_id.strip():
        raise ValidationError(
            "choose a model first" if conn.provider != "azure_openai" else "enter the deployment name"
        )
    key = conn.need_secret()
    started = time.perf_counter()
    async with _client() as http:
        try:
            adapter = ADAPTERS[PROVIDERS[conn.provider].adapter](conn.spec(), api_key=key, http=http)
            resp = await adapter.generate(
                InferenceRequest(
                    messages=[{"role": "user", "content": TEST_PROMPT}], params={"max_output_tokens": 256}
                )
            )
        except InferenceError as exc:
            message = exc.message
            if conn.provider == "self_hosted":
                message = self_hosted.explain(conn.endpoint() or "", exc.code.value, exc.message)
            return {
                "ok": False,
                "code": exc.code.value,
                "message": message,
                "status_code": exc.status_code,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
        server = (
            await self_hosted.server_info(http, conn.endpoint() or "", key or None)
            if conn.provider == "self_hosted"
            else None
        )
    out: dict[str, Any] = {
        "ok": True,
        "latency_ms": resp.latency_ms,
        "model_version": resp.model_version,
        "reply": resp.text.strip()[:200],
        "finish_reason": resp.finish_reason.value,
        "input_tokens": resp.usage.input_tokens,
        "output_tokens": resp.usage.output_tokens,
    }
    if server is not None:
        out["server"] = server
    return out


async def list_models(conn: Connection) -> list[dict[str, Any]]:
    """The chat models this key can use, newest names first where the provider says so."""
    key = conn.need_secret()
    async with _client() as http:
        try:
            if conn.provider == "gemini":
                base = get_settings().gemini_base_url.rstrip("/")
                r = await http.get(
                    f"{base}/models", params={"pageSize": 1000}, headers={"x-goog-api-key": key}
                )
                _raise(r)
                return [
                    {
                        "id": m["name"].removeprefix("models/"),
                        "label": m.get("displayName") or m["name"],
                        "context_window": m.get("inputTokenLimit"),
                        "description": m.get("description") or "",
                    }
                    for m in r.json().get("models", [])
                    if "generateContent" in (m.get("supportedGenerationMethods") or [])
                ]
            if conn.provider == "vertex_ai":
                return await _vertex_models(conn, key, http)
            if conn.provider == "self_hosted":
                return await self_hosted.list_models(http, conn.endpoint() or "", key or None)
            if conn.provider == "openai":
                headers = {"authorization": f"Bearer {key}"}
                if conn.organization:
                    headers["openai-organization"] = conn.organization
                r = await http.get(f"{conn.endpoint()}/models", headers=headers)
                _raise(r)
                ids = sorted((m["id"] for m in r.json().get("data", [])), reverse=True)
                skip = (
                    "embedding",
                    "tts",
                    "whisper",
                    "dall-e",
                    "moderation",
                    "transcribe",
                    "image",
                    "realtime",
                )
                return [{"id": i, "label": i} for i in ids if not any(s in i for s in skip)]
            if conn.provider == "anthropic":
                r = await http.get(
                    f"{ANTHROPIC_URL}/v1/models",
                    params={"limit": 1000},
                    headers={"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION},
                )
                _raise(r)
                return [
                    {"id": m["id"], "label": m.get("display_name") or m["id"]}
                    for m in r.json().get("data", [])
                ]
        except httpx.HTTPError as exc:
            raise ValidationError(f"couldn't reach the provider: {type(exc).__name__}") from exc
    return []  # Azure: deployments are named by the user


# Shown when the publisher-model listing is not available to the account.
VERTEX_GEMINI = [
    ("gemini-2.5-pro", "Gemini 2.5 Pro", 1_048_576),
    ("gemini-2.5-flash", "Gemini 2.5 Flash", 1_048_576),
    ("gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite", 1_048_576),
    ("gemini-2.0-flash-001", "Gemini 2.0 Flash", 1_048_576),
    ("gemini-2.0-flash-lite-001", "Gemini 2.0 Flash-Lite", 1_048_576),
]


async def _vertex_models(conn: Connection, key: str, http: httpx.AsyncClient) -> list[dict[str, Any]]:
    """Sign in (which checks the credentials), then list Google's Gemini models for the region."""
    try:
        creds = parse_credentials(key)
        token = await TOKENS.get(creds, http)
    except InferenceError as exc:
        raise ValidationError(exc.message) from exc
    location = conn.location or DEFAULT_LOCATION
    r = await http.get(
        f"{api_host(location, creds['universe_domain'])}/v1beta1/publishers/google/models",
        params={"pageSize": 300, "listAllVersions": "false"},
        headers={"authorization": f"Bearer {token}", "x-goog-user-project": conn.project_id or ""},
    )
    found: list[dict[str, Any]] = []
    if r.status_code == 200:
        for m in r.json().get("publisherModels", []):
            mid = str(m.get("name", "")).rsplit("/", 1)[-1]
            if mid.startswith("gemini") and "embedding" not in mid:
                found.append({"id": mid, "label": mid})
    if not found:
        found = [{"id": i, "label": n, "context_window": c} for i, n, c in VERTEX_GEMINI]
    return sorted(found, key=lambda m: m["id"], reverse=True)


def _raise(r: httpx.Response) -> None:
    if r.status_code == 200:
        return
    try:
        body = r.json()
        err = body.get("error") if isinstance(body, dict) else None
        msg = (err.get("message") if isinstance(err, dict) else err) or r.text[:300]
    except ValueError:
        msg = r.text[:300]
    if r.status_code in (401, 403):
        raise ValidationError(f"the provider rejected the API key: {msg}")
    raise ValidationError(f"the provider answered {r.status_code}: {msg}")


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9\-_.]+", "-", text.lower()).strip("-._")
    return (s or "model")[:99]


async def create_integration(session: AsyncSession, body: IntegrationCreate) -> Model:
    """A model (reused when its slug exists) plus a deployment holding the connection; a typed
    key is encrypted and stored, never echoed back."""
    p = PROVIDERS[body.provider]
    body.need_secret()
    model_id = body.model_id.strip()
    slug = _slugify(model_id.rsplit("/", 1)[-1] if body.provider != "azure_openai" else body.display_name)
    hosted = body.provider == "self_hosted"
    model = await session.scalar(select(Model).where(Model.slug == slug))
    if model is None:
        model = Model(
            slug=slug,
            display_name=body.display_name.strip(),
            provider=self_hosted.developer_of(model_id) if hosted else p.vendor,
            model_type=ModelType.OPEN_WEIGHT if hosted else ModelType.PROPRIETARY,
            family=(body.family or "").strip() or None,
            context_window=body.context_window,
            description=body.description,
            capabilities=ModelCapabilities.model_validate({}).model_dump(),
            metadata_={"added_via": "ui", "integration": body.provider},
        )
        session.add(model)
        await session.flush()

    name = f"{model_id}@{body.provider}"[:150]
    if await session.scalar(select(Deployment).where(Deployment.name == name)):
        n = 2
        while await session.scalar(select(Deployment).where(Deployment.name == f"{name}-{n}")):
            n += 1
        name = f"{name}-{n}"

    settings = body.deployment_settings() | {"integration": body.provider}
    if typed := body.typed_secret():
        cred = await credentials.store(session, body.provider, typed)
        ref: str | None = f"{credentials.PREFIX}{cred.id}"
        settings["key_hint"] = cred.hint
    elif body.credential_env:
        ref = body.credential_env
        settings["key_hint"] = f"env {body.credential_env}"
    else:
        ref = None  # a self-hosted server without a key
    session.add(
        Deployment(
            model_id=model.id,
            name=name,
            pathway=Pathway.GPU if hosted else Pathway.API,
            adapter=p.adapter,
            provider_model_id=model_id,
            endpoint_url=body.endpoint(),
            credential_ref=ref,
            rate_limit_rpm=None,
            max_concurrency=4,
            settings=settings,
        )
    )
    await session.flush()
    return model


def catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": p.id,
            "name": p.name,
            "vendor": p.vendor,
            "adapter": p.adapter,
            "description": p.description,
            "docs_url": p.docs_url,
            "key_url": p.key_url,
            "lists_models": p.lists_models,
            "fields": [f.__dict__ for f in p.fields],
        }
        for p in PROVIDERS.values()
    ]
