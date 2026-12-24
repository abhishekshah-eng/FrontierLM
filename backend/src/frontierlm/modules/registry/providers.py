"""Provider integrations: the catalog the "Add model" screen shows, a connection test that sends
one tiny request with unsaved settings, the models an API key can use, and saving a model with
its deployment (and encrypted key) in one step.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ConflictError, ValidationError
from frontierlm.modules.inference.adapters import ADAPTERS
from frontierlm.modules.inference.adapters.anthropic import API_VERSION as ANTHROPIC_VERSION
from frontierlm.modules.inference.adapters.anthropic import DEFAULT_BASE_URL as ANTHROPIC_URL
from frontierlm.modules.inference.adapters.openai_compatible import AZURE_DEFAULT_API_VERSION
from frontierlm.modules.inference.types import DeploymentSpec, InferenceError, InferenceRequest
from frontierlm.modules.registry import credentials
from frontierlm.modules.registry.capabilities import ModelCapabilities
from frontierlm.modules.registry.models import Deployment, Model

ProviderId = Literal["gemini", "openai", "anthropic", "azure_openai"]
OPENAI_URL = "https://api.openai.com/v1"
TEST_PROMPT = "Reply with the single word: OK"


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    kind: Literal["text", "secret", "url", "select"] = "text"
    required: bool = False
    placeholder: str = ""
    help: str = ""
    default: str | None = None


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

    @field_validator("endpoint_url", "organization", "credential_env", mode="before")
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
        return self

    def secret(self) -> str | None:
        if self.api_key and self.api_key.get_secret_value().strip():
            return self.api_key.get_secret_value().strip()
        if self.credential_env:
            return get_settings().resolve_secret(self.credential_env)
        return None

    def need_secret(self) -> str:
        key = self.secret()
        if not key:
            raise ValidationError(
                f"environment variable {self.credential_env} is not set"
                if self.credential_env and not self.api_key
                else "enter an API key"
            )
        return key

    def deployment_settings(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.provider == "azure_openai":
            out["api_version"] = self.api_version or AZURE_DEFAULT_API_VERSION
        if self.provider == "openai":
            out["max_tokens_param"] = "max_completion_tokens"
            if self.organization:
                out["organization"] = self.organization
        return out

    def endpoint(self) -> str | None:
        if self.provider == "openai":
            return self.endpoint_url or OPENAI_URL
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
    display_name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(None, max_length=100, pattern=r"^[a-z0-9][a-z0-9\-_.]{1,98}$")
    identifier: str | None = Field(
        None, max_length=150, description="Your own name for this model connection (unique)"
    )
    description: str = Field("", max_length=2000)
    context_window: int | None = Field(None, ge=1)
    input_price_per_mtok: Decimal | None = Field(None, ge=0)
    output_price_per_mtok: Decimal | None = Field(None, ge=0)
    rate_limit_rpm: int | None = Field(None, ge=1)
    max_concurrency: int = Field(4, ge=1, le=512)

    @field_validator("slug", "identifier", mode="before")
    @classmethod
    def _blank_names(cls, v: Any) -> Any:
        return (v.strip() or None) if isinstance(v, str) else v

    @model_validator(mode="after")
    def _model(self) -> IntegrationCreate:
        if not self.model_id.strip():
            raise ValueError(
                "choose a model" if self.provider != "azure_openai" else "enter the deployment name"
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
            return {
                "ok": False,
                "code": exc.code.value,
                "message": exc.message,
                "status_code": exc.status_code,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
    return {
        "ok": True,
        "latency_ms": resp.latency_ms,
        "model_version": resp.model_version,
        "reply": resp.text.strip()[:200],
        "finish_reason": resp.finish_reason.value,
        "input_tokens": resp.usage.input_tokens,
        "output_tokens": resp.usage.output_tokens,
    }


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
    if not body.secret():
        body.need_secret()
    slug = body.slug or _slugify(body.model_id if body.provider != "azure_openai" else body.display_name)
    model = await session.scalar(select(Model).where(Model.slug == slug))
    if model is None:
        model = Model(
            slug=slug,
            display_name=body.display_name.strip(),
            provider=p.vendor,
            family=None,
            context_window=body.context_window,
            input_price_per_mtok=body.input_price_per_mtok,
            output_price_per_mtok=body.output_price_per_mtok,
            description=body.description,
            capabilities=ModelCapabilities.model_validate({}).model_dump(),
            metadata_={"added_via": "ui", "integration": body.provider},
        )
        session.add(model)
        await session.flush()

    name = body.identifier or f"{slug}@{body.provider}"
    if await session.scalar(select(Deployment).where(Deployment.name == name)):
        if body.identifier:
            raise ConflictError(f"the identifier '{name}' is already used by another model")
        n = 2
        while await session.scalar(select(Deployment).where(Deployment.name == f"{name}-{n}")):
            n += 1
        name = f"{name}-{n}"

    settings = body.deployment_settings() | {"integration": body.provider}
    if body.api_key and body.api_key.get_secret_value().strip():
        cred = await credentials.store(session, body.provider, body.api_key.get_secret_value().strip())
        ref: str | None = f"{credentials.PREFIX}{cred.id}"
        settings["key_hint"] = cred.hint
    else:
        ref = body.credential_env
        settings["key_hint"] = f"env {body.credential_env}"
    session.add(
        Deployment(
            model_id=model.id,
            name=name,
            adapter=p.adapter,
            provider_model_id=body.model_id.strip(),
            endpoint_url=body.endpoint(),
            credential_ref=ref,
            rate_limit_rpm=body.rate_limit_rpm,
            max_concurrency=body.max_concurrency,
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
