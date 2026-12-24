from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

import httpx
from pydantic import BaseModel, ConfigDict

from frontierlm.modules.inference.types import (
    DeploymentSpec,
    ErrorCode,
    InferenceError,
    InferenceRequest,
    InferenceResponse,
)
from frontierlm.modules.registry.capabilities import ModelCapabilities


class ProviderOptions(BaseModel):
    """Provider-specific settings of an inference config (the ``provider_options.<adapter>`` block).

    Subclasses declare their fields (extra keys are rejected) and check them against the
    model's capabilities, e.g. "thinking cannot be disabled on this model".
    """

    model_config = ConfigDict(extra="forbid")

    def capability_errors(self, caps: ModelCapabilities) -> list[str]:
        return []


class NoOptions(ProviderOptions):
    """Adapter without provider-specific options."""


class InferenceAdapter(ABC):
    """Translates the standard InferenceRequest into one provider's wire format and back."""

    name: ClassVar[str]
    requires_api_key: ClassVar[bool] = True
    options_model: ClassVar[type[ProviderOptions]] = NoOptions
    supports_images: ClassVar[bool] = False  # can send ``InferenceRequest.images``

    def __init__(self, deployment: DeploymentSpec, *, api_key: str | None, http: httpx.AsyncClient) -> None:
        if self.requires_api_key and not api_key:
            raise InferenceError(
                ErrorCode.CONFIG_ERROR,
                f"Missing credential: set env var {deployment.credential_ref or '<credential_ref>'}",
            )
        self.deployment = deployment
        self.api_key = api_key
        self.http = http

    @abstractmethod
    async def generate(self, request: InferenceRequest) -> InferenceResponse: ...


def classify_http_error(status: int, message: str, retry_after: float | None = None) -> InferenceError:
    lowered = message.lower()
    if status == 429:
        return InferenceError(ErrorCode.RATE_LIMITED, message, status_code=status, retry_after=retry_after)
    if status in (401, 403):
        return InferenceError(ErrorCode.AUTH_FAILED, message, status_code=status)
    if status == 404:
        return InferenceError(ErrorCode.MODEL_NOT_FOUND, message, status_code=status)
    if status in (400, 413, 422):
        if "api key" in lowered or "api_key" in lowered:
            return InferenceError(ErrorCode.AUTH_FAILED, message, status_code=status)
        if "context" in lowered or "too long" in lowered or ("token" in lowered and "exceed" in lowered):
            return InferenceError(ErrorCode.CONTEXT_LENGTH_EXCEEDED, message, status_code=status)
        return InferenceError(ErrorCode.INVALID_REQUEST, message, status_code=status)
    if status == 408:
        return InferenceError(ErrorCode.TIMEOUT, message, status_code=status)
    if status >= 500:
        return InferenceError(
            ErrorCode.PROVIDER_UNAVAILABLE, message, status_code=status, retry_after=retry_after
        )
    return InferenceError(ErrorCode.UNKNOWN, message, status_code=status)


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(float(value.rstrip("s")), 0.0)
    except ValueError:
        return None
