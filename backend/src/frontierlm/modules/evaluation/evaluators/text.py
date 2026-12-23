"""Free-text answer evaluators: final-answer extraction + normalized / numeric comparison."""

from __future__ import annotations

import re
import string
from decimal import Decimal, InvalidOperation
from typing import Any

from frontierlm.modules.evaluation.evaluators.base import Evaluator, ScoreResult

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_BOXED = re.compile(r"\\boxed\{((?:[^{}]|\{[^{}]*\})*)\}")
_ANSWER = re.compile(r"(?:final\s+answer|answer|label)\s*(?:is|:|=)\s*(.+)", re.IGNORECASE)
_HASHES = re.compile(r"####\s*(.+)")
_NUMBER = re.compile(r"-?\$?\d[\d,]*(?:\.\d+)?|-?\.\d+")
_ARTICLES = re.compile(r"\b(a|an|the)\b")


def extract_final_answer(output: str) -> tuple[str | None, str]:
    """The model's final answer: \\boxed{} › '#### x' › 'Answer: x' (last) › last non-empty line."""
    text = _THINK.sub("", output or "").strip()
    if not text:
        return None, "empty"
    for name, pattern in (("boxed", _BOXED), ("hashes", _HASHES), ("answer_prefix", _ANSWER)):
        hits = pattern.findall(text)
        if hits:
            return hits[-1].strip().strip("*`").strip(), name
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[-1].strip(), "last_line"


def normalize_text(s: str) -> str:
    s = s.lower().replace("**", "")
    s = "".join(ch for ch in s if ch not in string.punctuation)
    s = _ARTICLES.sub(" ", s)
    return " ".join(s.split())


def to_number(s: str) -> Decimal | None:
    hits = _NUMBER.findall(s or "")
    if not hits:
        return None
    raw = hits[-1].replace(",", "").replace("$", "")
    try:
        return Decimal(raw).normalize()
    except InvalidOperation:
        return None


def reference_number(s: str) -> Decimal | None:
    """A reference counts as numeric only if it is *just* a number (so 'x + 1' stays symbolic)."""
    cleaned = (s or "").strip().replace(",", "").replace("$", "").rstrip("%").strip()
    try:
        return Decimal(cleaned).normalize() if _NUMBER.fullmatch(cleaned) else None
    except InvalidOperation:
        return None


def references(reference: dict[str, Any]) -> list[str]:
    main = reference.get("answer", reference.get("label"))
    refs = [] if main is None else [str(main)]
    aliases = reference.get("aliases") or reference.get("answers") or []
    if isinstance(aliases, list):
        refs += [str(a) for a in aliases]
    return refs


class ExactMatchEvaluator(Evaluator):
    name = "exact_match"
    version = "1.1.0"
    description = (
        "Extracts the final answer (\\boxed{}, '####', 'Answer:', or last line) and compares it with "
        "reference answer/label/aliases after normalization (case, punctuation, articles, whitespace)."
    )
    task_types = ("short_answer", "classification", "multimodal_qa", "math")

    def score(self, *, sample_input: dict[str, Any], reference: dict[str, Any], output: str) -> ScoreResult:
        refs = references(reference)
        extracted, method = extract_final_answer(output)
        got = normalize_text(extracted or "")
        whole = normalize_text(_THINK.sub("", output or ""))
        normalized_refs = [normalize_text(r) for r in refs]
        correct = bool(got) and (got in normalized_refs or whole in normalized_refs)
        return ScoreResult(
            score=1.0 if correct else 0.0,
            is_correct=correct,
            valid=bool(got),
            extracted_answer=(extracted or "")[:200] or None,
            expected_answer=refs[0] if refs else None,
            details={"method": method},
        )


class NumericMatchEvaluator(Evaluator):
    name = "numeric_match"
    version = "1.0.0"
    description = (
        "Extracts the final number from the answer and compares numerically "
        "(ignores commas, $, trailing zeros)."
    )
    task_types = ("math", "short_answer")

    def score(self, *, sample_input: dict[str, Any], reference: dict[str, Any], output: str) -> ScoreResult:
        refs = references(reference)
        extracted, method = extract_final_answer(output)
        got = to_number(extracted or "")
        expected = [n for n in (reference_number(r) for r in refs) if n is not None]
        if expected:
            correct = got is not None and got in expected
        else:  # non-numeric reference → fall back to text comparison
            correct = bool(extracted) and normalize_text(extracted or "") in [normalize_text(r) for r in refs]
        return ScoreResult(
            score=1.0 if correct else 0.0,
            is_correct=correct,
            valid=got is not None or bool(extracted),
            extracted_answer=str(got) if got is not None else (extracted or "")[:200] or None,
            expected_answer=refs[0] if refs else None,
            details={"method": method},
        )
