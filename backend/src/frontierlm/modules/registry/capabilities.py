"""What a model supports. Inference configs are validated against this."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ModelCapabilities(BaseModel):
    thinking: Literal["none", "optional", "required"] = Field(
        "none", description="none: no reasoning mode · optional: can be toggled · required: always on"
    )
    thinking_control: Literal["budget", "level"] | None = Field(
        None, description="How reasoning is controlled: a token budget (Gemini 2.5) or a level (Gemini 3)"
    )
    thinking_budget_range: tuple[int, int] | None = Field(None, description="Allowed positive budgets")
    thinking_levels: list[str] | None = None
    max_output_tokens: int | None = None
    supports_temperature: bool = True
    supports_seed: bool = True

    model_config = {"extra": "forbid"}
