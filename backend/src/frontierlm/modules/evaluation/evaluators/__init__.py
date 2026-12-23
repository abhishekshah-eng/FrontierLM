"""Evaluator registry. Add code-execution, F1, LLM-judge, … evaluators here."""

from __future__ import annotations

from typing import Any

from frontierlm.core.errors import NotFoundError
from frontierlm.modules.evaluation.evaluators.base import Evaluator, ScoreResult
from frontierlm.modules.evaluation.evaluators.mcq import MultipleChoiceLetterEvaluator
from frontierlm.modules.evaluation.evaluators.text import ExactMatchEvaluator, NumericMatchEvaluator

EVALUATORS: dict[str, type[Evaluator]] = {
    MultipleChoiceLetterEvaluator.name: MultipleChoiceLetterEvaluator,
    ExactMatchEvaluator.name: ExactMatchEvaluator,
    NumericMatchEvaluator.name: NumericMatchEvaluator,
}


def get_evaluator(name: str, config: dict[str, Any] | None = None) -> Evaluator:
    try:
        return EVALUATORS[name](config)
    except KeyError as exc:
        raise NotFoundError(f"Unknown evaluator '{name}'", details={"available": list(EVALUATORS)}) from exc


__all__ = ["EVALUATORS", "Evaluator", "ScoreResult", "get_evaluator"]
