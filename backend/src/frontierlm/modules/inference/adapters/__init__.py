"""Adapter registry. One adapter per provider wire protocol."""

from __future__ import annotations

from frontierlm.modules.inference.adapters.base import InferenceAdapter
from frontierlm.modules.inference.adapters.gemini import GeminiAdapter
from frontierlm.modules.inference.adapters.openai_compatible import OpenAICompatibleAdapter

ADAPTERS: dict[str, type[InferenceAdapter]] = {
    GeminiAdapter.name: GeminiAdapter,
    OpenAICompatibleAdapter.name: OpenAICompatibleAdapter,
}

__all__ = ["ADAPTERS", "InferenceAdapter"]
