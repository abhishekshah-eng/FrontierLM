"""Pure domain model of an inference config (no I/O). Shared by the YAML parser, API and sync."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from frontierlm.core.hashing import checksum

KEY_SEPARATOR = "--"
VARIANT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
CONFIG_KEY_HELP = "<model-id>--<variant>, e.g. gemini-2.5-flash--thinking-high"


class GenerationSettings(BaseModel):
    """Settings every provider understands. Adapters translate them to their wire format."""

    model_config = ConfigDict(extra="forbid")

    temperature: float | None = Field(None, ge=0, le=2)
    top_p: float | None = Field(None, ge=0, le=1)
    top_k: int | None = Field(None, ge=1)
    max_output_tokens: int = Field(1024, ge=1, le=1_000_000)
    stop_sequences: list[str] = Field(default_factory=list, max_length=8)
    seed: int | None = None


class InferenceConfigSpec(BaseModel):
    """The content of one YAML config file."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., description=CONFIG_KEY_HELP)
    model: str = Field(..., description="Model id (slug) in the registry")
    name: str = Field(..., min_length=1, max_length=150)
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    generation: GenerationSettings = Field(default_factory=GenerationSettings)
    provider_options: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Per-adapter options, e.g. {gemini: {thinking_budget: 1024}}"
    )

    @model_validator(mode="after")
    def _key_follows_convention(self) -> InferenceConfigSpec:
        prefix = f"{self.model}{KEY_SEPARATOR}"
        if not self.id.startswith(prefix):
            raise ValueError(f"id '{self.id}' must start with '{prefix}' ({CONFIG_KEY_HELP})")
        variant = self.id[len(prefix) :]
        if not VARIANT_RE.match(variant):
            raise ValueError(
                f"variant '{variant}' must be lowercase letters, digits and '-' ({CONFIG_KEY_HELP})"
            )
        return self

    @property
    def variant(self) -> str:
        return self.id[len(self.model) + len(KEY_SEPARATOR) :]

    def content_checksum(self) -> str:
        """Checksum of the normalized content: comments/formatting changes don't create versions."""
        return checksum(self.model_dump(mode="json"))
