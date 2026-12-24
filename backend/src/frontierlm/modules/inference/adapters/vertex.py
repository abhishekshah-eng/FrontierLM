"""Google Vertex AI adapter: Gemini models in a Google Cloud project, signed in with OAuth user
credentials (``type: authorized_user``: client id, client secret and refresh token).

The stored credential is that JSON. Before a call the refresh token is exchanged for a short-lived
access token, which is cached per credential until shortly before it expires. Requests and
responses use the same Gemini format as the Gemini API adapter.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any
from urllib.parse import quote

import httpx

from frontierlm.modules.inference.adapters.base import InferenceAdapter
from frontierlm.modules.inference.adapters.gemini import (
    GeminiOptions,
    build_payload,
    classify_gemini_error,
    parse_response,
)
from frontierlm.modules.inference.types import (
    DeploymentSpec,
    ErrorCode,
    InferenceError,
    InferenceRequest,
    InferenceResponse,
)

DEFAULT_LOCATION = "us-central1"
DEFAULT_UNIVERSE = "googleapis.com"
_EARLY = 300  # refresh this many seconds before the token expires


def parse_credentials(raw: str | None) -> dict[str, str]:
    """The authorized_user JSON, checked. Raises CONFIG_ERROR with a readable reason."""
    try:
        creds = json.loads(raw or "")
    except ValueError as exc:
        raise InferenceError(ErrorCode.CONFIG_ERROR, "Vertex AI credentials are not valid JSON") from exc
    if not isinstance(creds, dict):
        raise InferenceError(ErrorCode.CONFIG_ERROR, "Vertex AI credentials must be a JSON object")
    kind = creds.get("type") or "authorized_user"
    if kind != "authorized_user":
        raise InferenceError(
            ErrorCode.CONFIG_ERROR,
            f"credential type '{kind}' is not supported; use OAuth user credentials (authorized_user)",
        )
    missing = [k for k in ("client_id", "client_secret", "refresh_token") if not creds.get(k)]
    if missing:
        raise InferenceError(ErrorCode.CONFIG_ERROR, f"Vertex AI credentials lack {', '.join(missing)}")
    return {
        "type": "authorized_user",
        "client_id": str(creds["client_id"]),
        "client_secret": str(creds["client_secret"]),
        "refresh_token": str(creds["refresh_token"]),
        "universe_domain": str(creds.get("universe_domain") or DEFAULT_UNIVERSE),
    }


def token_url(universe: str) -> str:
    return f"https://oauth2.{universe}/token"


def api_host(location: str, universe: str) -> str:
    return (
        f"https://aiplatform.{universe}"
        if location == "global"
        else f"https://{location}-aiplatform.{universe}"
    )


def model_url(project: str, location: str, model: str, universe: str = DEFAULT_UNIVERSE) -> str:
    """generateContent URL. ``model`` may be a bare id (gemini-2.5-pro) or a full resource name
    (publishers/google/models/…, or projects/…/models/… for a tuned model)."""
    m = model.strip().strip("/")
    if m.startswith("projects/"):
        path = m
    else:
        if not m.startswith("publishers/"):
            m = f"publishers/google/models/{m}"
        path = f"projects/{quote(project, safe='')}/locations/{quote(location, safe='')}/{m}"
    return f"{api_host(location, universe)}/v1/{path}:generateContent"


class TokenCache:
    """Access tokens per credential (keyed by a hash, never the secret itself)."""

    def __init__(self) -> None:
        self._tokens: dict[str, tuple[str, float]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def key(creds: dict[str, str]) -> str:
        return hashlib.sha256(f"{creds['client_id']}\0{creds['refresh_token']}".encode()).hexdigest()

    async def get(self, creds: dict[str, str], http: httpx.AsyncClient) -> str:
        k = self.key(creds)
        hit = self._tokens.get(k)
        if hit and hit[1] > time.time():
            return hit[0]
        async with self._locks.setdefault(k, asyncio.Lock()):
            hit = self._tokens.get(k)
            if hit and hit[1] > time.time():
                return hit[0]
            token, ttl = await refresh_access_token(creds, http)
            self._tokens[k] = (token, time.time() + max(ttl - _EARLY, 30))
            return token

    def drop(self, creds: dict[str, str]) -> None:
        self._tokens.pop(self.key(creds), None)


TOKENS = TokenCache()


async def refresh_access_token(creds: dict[str, str], http: httpx.AsyncClient) -> tuple[str, int]:
    try:
        r = await http.post(
            token_url(creds["universe_domain"]),
            data={
                "grant_type": "refresh_token",
                "client_id": creds["client_id"],
                "client_secret": creds["client_secret"],
                "refresh_token": creds["refresh_token"],
            },
        )
    except httpx.TimeoutException as exc:
        raise InferenceError(ErrorCode.TIMEOUT, f"Google sign-in timed out: {exc}") from exc
    except httpx.TransportError as exc:
        raise InferenceError(ErrorCode.NETWORK_ERROR, f"Google sign-in failed: {type(exc).__name__}") from exc
    try:
        body: dict[str, Any] = r.json()
    except ValueError:
        body = {}
    if r.status_code != 200 or not body.get("access_token"):
        reason = body.get("error_description") or body.get("error") or r.text[:300] or r.reason_phrase
        code = ErrorCode.AUTH_FAILED if r.status_code in (400, 401, 403) else ErrorCode.PROVIDER_UNAVAILABLE
        raise InferenceError(code, f"Google sign-in failed: {reason}", status_code=r.status_code)
    return str(body["access_token"]), int(body.get("expires_in") or 3600)


class VertexAIAdapter(InferenceAdapter):
    name = "vertex_ai"
    options_model = GeminiOptions
    supports_images = True

    def __init__(self, deployment: DeploymentSpec, *, api_key: str | None, http: httpx.AsyncClient) -> None:
        super().__init__(deployment, api_key=api_key, http=http)
        self.creds = parse_credentials(api_key)
        self.project = str(deployment.settings.get("project_id") or "")
        self.location = str(deployment.settings.get("location") or DEFAULT_LOCATION)
        if not self.project and not deployment.provider_model_id.startswith("projects/"):
            raise InferenceError(ErrorCode.CONFIG_ERROR, "Vertex AI needs a Google Cloud project ID")

    async def generate(self, request: InferenceRequest) -> InferenceResponse:
        url = model_url(
            self.project, self.location, self.deployment.provider_model_id, self.creds["universe_domain"]
        )
        payload = build_payload(request)
        for attempt in (1, 2):
            token = await TOKENS.get(self.creds, self.http)
            headers = {"authorization": f"Bearer {token}", "content-type": "application/json"}
            started = time.perf_counter()
            try:
                resp = await self.http.post(url, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                raise InferenceError(ErrorCode.TIMEOUT, f"Request timed out: {exc}") from exc
            except httpx.TransportError as exc:
                raise InferenceError(ErrorCode.NETWORK_ERROR, f"{type(exc).__name__}: {exc}") from exc
            latency_ms = int((time.perf_counter() - started) * 1000)
            if resp.status_code == 401 and attempt == 1:  # token revoked or expired early: sign in again once
                TOKENS.drop(self.creds)
                continue
            if resp.status_code != 200:
                raise classify_gemini_error(resp)
            return parse_response(resp.json(), latency_ms)
        raise InferenceError(ErrorCode.AUTH_FAILED, "Vertex AI rejected a fresh access token")
