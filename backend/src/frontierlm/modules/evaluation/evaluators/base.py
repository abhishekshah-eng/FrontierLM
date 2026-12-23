"""Evaluator contract. Evaluators are pure functions of (sample, model output) → score.

They never call models themselves (LLM-as-judge evaluators will get an injected client),
so scoring is cheap to re-run whenever an evaluator improves — bump ``version`` when logic changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar


@dataclass(slots=True)
class ScoreResult:
    score: float
    is_correct: bool
    valid: bool  # False → output could not be parsed into an answer
    extracted_answer: str | None
    expected_answer: str | None
    details: dict[str, Any] = field(default_factory=dict)


class Evaluator(ABC):
    name: ClassVar[str]
    version: ClassVar[str]
    description: ClassVar[str]
    task_types: ClassVar[tuple[str, ...]]

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or {}

    @abstractmethod
    def score(
        self, *, sample_input: dict[str, Any], reference: dict[str, Any], output: str
    ) -> ScoreResult: ...

    @classmethod
    def describe(cls) -> dict[str, Any]:
        return {
            "name": cls.name,
            "version": cls.version,
            "description": cls.description,
            "task_types": list(cls.task_types),
        }
