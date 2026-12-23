"""Aggregate per-sample scores into benchmark metrics.

Definitions (shown in the UI so numbers are never ambiguous):
  accuracy      = correct / answered            (answered = model returned output, valid or not)
  coverage      = answered / planned            (inference failures lower coverage, not accuracy)
  ci95          = Wilson score interval on accuracy
  macro_accuracy= unweighted mean of per-subset accuracies
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ScoredItem:
    subset: str | None
    category: str | None
    answered: bool
    valid: bool
    correct: bool


def wilson_interval(successes: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _group(items: list[ScoredItem]) -> dict[str, Any]:
    answered = [i for i in items if i.answered]
    correct = sum(1 for i in answered if i.correct)
    n = len(answered)
    lo, hi = wilson_interval(correct, n)
    return {
        "accuracy": correct / n if n else None,
        "ci95": [lo, hi] if n else None,
        "correct": correct,
        "answered": n,
        "planned": len(items),
        "invalid": sum(1 for i in answered if not i.valid),
    }


def compute_metrics(items: list[ScoredItem]) -> dict[str, Any]:
    overall = _group(items)
    by_subset: dict[str, list[ScoredItem]] = defaultdict(list)
    by_category: dict[str, list[ScoredItem]] = defaultdict(list)
    for item in items:
        by_subset[item.subset or "all"].append(item)
        by_category[item.category or "Other"].append(item)

    subsets = {k: _group(v) for k, v in sorted(by_subset.items())}
    subset_accs = [g["accuracy"] for g in subsets.values() if g["accuracy"] is not None]
    planned = len(items)
    return {
        "primary_metric": "accuracy",
        **overall,
        "macro_accuracy": sum(subset_accs) / len(subset_accs) if subset_accs else None,
        "coverage": overall["answered"] / planned if planned else 0.0,
        "inference_failed": planned - overall["answered"],
        "invalid_rate": overall["invalid"] / overall["answered"] if overall["answered"] else None,
        "by_category": {k: _group(v) for k, v in sorted(by_category.items())},
        "by_subset": subsets,
    }
