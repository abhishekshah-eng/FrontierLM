"""Provider-neutral inference contract shared by every adapter (API and GPU pathways)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    RATE_LIMITED = "RATE_LIMITED"
    QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
    AUTH_FAILED = "AUTH_FAILED"
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    INVALID_REQUEST = "INVALID_REQUEST"
    CONTEXT_LENGTH_EXCEEDED = "CONTEXT_LENGTH_EXCEEDED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    TIMEOUT = "TIMEOUT"
    NETWORK_ERROR = "NETWORK_ERROR"
    EMPTY_RESPONSE = "EMPTY_RESPONSE"
    PROMPT_RENDER_FAILED = "PROMPT_RENDER_FAILED"
    CONFIG_ERROR = "CONFIG_ERROR"
    UNKNOWN = "UNKNOWN"


# Worth retrying the same request later.
RETRYABLE_CODES = frozenset(
    {ErrorCode.RATE_LIMITED, ErrorCode.PROVIDER_UNAVAILABLE, ErrorCode.TIMEOUT, ErrorCode.NETWORK_ERROR}
)
# Every remaining job of the run would fail the same way → pause the run instead of burning jobs.
RUN_FATAL_CODES = frozenset(
    {ErrorCode.AUTH_FAILED, ErrorCode.QUOTA_EXHAUSTED, ErrorCode.MODEL_NOT_FOUND, ErrorCode.CONFIG_ERROR}
)


class InferenceError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
        raw: Any = None,
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after
        self.raw = raw

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE_CODES

    @property
    def run_fatal(self) -> bool:
        return self.code in RUN_FATAL_CODES


class FinishReason(StrEnum):
    STOP = "stop"
    LENGTH = "length"
    CONTENT_FILTER = "content_filter"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class ImageInput:
    """An image sent with the final user message (bytes are never stored with the result)."""

    mime: str
    data: bytes
    sha256: str
    asset_id: str | None = None

    def ref(self) -> dict[str, Any]:
        return {"asset_id": self.asset_id, "sha256": self.sha256, "mime": self.mime, "bytes": len(self.data)}


@dataclass(slots=True)
class InferenceRequest:
    messages: list[dict[str, str]]  # [{"role": "system"|"user"|"assistant", "content": "..."}]
    params: dict[str, Any]  # common generation settings (temperature, max_output_tokens, ...)
    options: dict[str, Any] = field(default_factory=dict)  # this adapter's provider_options block
    trace_id: str | None = None
    # Images for the last user message, placed before its text (the record's input media).
    images: list[ImageInput] = field(default_factory=list)


@dataclass(slots=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None


@dataclass(slots=True)
class InferenceResponse:
    text: str
    finish_reason: FinishReason
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0
    provider_request_id: str | None = None
    model_version: str | None = None
    raw: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class DeploymentSpec:
    """Plain snapshot of a Deployment row, safe to cache across sessions."""

    id: str
    adapter: str
    provider_model_id: str
    endpoint_url: str | None
    credential_ref: str | None
    rate_limit_rpm: int | None
    max_concurrency: int
    settings: dict[str, Any]
