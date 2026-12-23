"""Multiple-choice evaluator: extract the chosen option letter, compare with the reference."""

from __future__ import annotations

import re
from typing import Any

from frontierlm.modules.evaluation.evaluators.base import Evaluator, ScoreResult

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_MARKDOWN = re.compile(r"[*_`#]")


def _patterns(letters: str) -> list[re.Pattern[str]]:
    L = f"[{letters}]"
    return [
        # "Answer: B", "The answer is (C)", "final answer: **D**"
        re.compile(rf"answer\s*(?:is|:|=)?\s*(?:option\s*)?[\(\[]?\s*({L})\b(?![a-z])", re.IGNORECASE),
        # "\boxed{B}"
        re.compile(rf"\\boxed\{{\s*({L})\s*\}}"),
        # "B" / "(B)" / "B." / "B)" — the whole output is just the letter
        re.compile(rf"^\s*[\(\[]?({L})[\)\]]?[\.:]?\s*$"),
        # Output starts with the letter: "B. Paris", "(B) Paris", "B) Paris", "B: Paris"
        re.compile(rf"^\s*[\(\[]?({L})[\)\]\.:](?:\s|$)"),
        # "option B" / "choice C"
        re.compile(rf"\b(?:option|choice)\s+[\(\[]?({L})\b", re.IGNORECASE),
    ]


def extract_choice(output: str, choices: list[str], letters: str = "ABCD") -> tuple[str | None, str]:
    """Return (letter, method). Prefer explicit answer statements; use the last one if several."""
    text = _MARKDOWN.sub("", _THINK.sub("", output or "")).strip()
    if not text:
        return None, "empty"
    for i, pattern in enumerate(_patterns(letters)):
        matches = pattern.findall(text)
        if matches:
            letter = matches[-1].upper()
            if letter in letters:
                return letter, f"pattern_{i}"
    # Output equals the text of exactly one option.
    norm = text.rstrip(".").strip().lower()
    hits = [letters[i] for i, c in enumerate(choices) if c.strip().lower() == norm]
    if len(hits) == 1:
        return hits[0], "choice_text"
    # Exactly one parenthesised letter anywhere, e.g. "... so (C) is correct".
    paren = set(re.findall(rf"\(([{letters}])\)", text))
    if len(paren) == 1:
        return paren.pop(), "parenthesised"
    return None, "unparsed"


class MultipleChoiceLetterEvaluator(Evaluator):
    name = "mcq_letter"
    version = "1.0.0"
    description = "Extracts the option letter (A-D) from the model output and checks exact match."
    task_types = ("multiple_choice",)

    def score(self, *, sample_input: dict[str, Any], reference: dict[str, Any], output: str) -> ScoreResult:
        choices = [str(c) for c in sample_input.get("choices", [])]
        letters = "ABCDEFGHIJ"[: len(choices) or 4]
        expected = str(reference.get("answer", "")).upper() or None
        extracted, method = extract_choice(output, choices, letters)
        correct = extracted is not None and extracted == expected
        return ScoreResult(
            score=1.0 if correct else 0.0,
            is_correct=correct,
            valid=extracted is not None,
            extracted_answer=extracted,
            expected_answer=expected,
            details={"method": method},
        )


class ExactMatchEvaluator(Evaluator):
    name = "exact_match"
    version = "1.0.0"
    description = "Normalized exact string match against reference['answer']."
    task_types = ("short_answer", "multiple_choice")

    def score(self, *, sample_input: dict[str, Any], reference: dict[str, Any], output: str) -> ScoreResult:
        def norm(s: str) -> str:
            return re.sub(r"\s+", " ", s.strip().lower().rstrip("."))

        expected = str(reference.get("answer", ""))
        got = norm(output or "")
        correct = bool(got) and got == norm(expected)
        return ScoreResult(
            score=1.0 if correct else 0.0,
            is_correct=correct,
            valid=bool(got),
            extracted_answer=(output or "").strip()[:200] or None,
            expected_answer=expected,
        )
