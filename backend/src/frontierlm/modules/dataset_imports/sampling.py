"""Reproducible sampling on a stream of records.

Every record gets a rank ``sha256(seed : external_id)``; a sample is the ``k`` lowest ranks
(per stratum when stratified). The result depends only on the seed, the parameters and the
record IDs — not on row order, chunking or which worker ran the import — so the same
parameters always select exactly the same records.
"""

from __future__ import annotations

import hashlib
import secrets
from collections import defaultdict
from dataclasses import dataclass
from math import floor

from frontierlm.modules.dataset_imports.domain import DETERMINISTIC_DEFAULT_SEED, SamplingSpec


def resolve_seed(spec: SamplingSpec) -> int:
    if spec.seed is not None:
        return spec.seed
    if spec.method == "deterministic":
        return DETERMINISTIC_DEFAULT_SEED
    return secrets.randbelow(2**31 - 1)


def rank(seed: int, external_id: str) -> int:
    return int.from_bytes(hashlib.sha256(f"{seed}:{external_id}".encode()).digest()[:8], "big")


@dataclass(slots=True)
class Candidate:
    index: int  # position in the spool
    rank: int
    stratum: tuple[str, ...]


def target_size(spec: SamplingSpec, population: int) -> int:
    if spec.size_mode == "percent":
        return max(1, round(population * spec.size / 100)) if population else 0
    return min(int(spec.size), population)


def allocate(counts: dict[tuple[str, ...], int], k: int) -> dict[tuple[str, ...], int]:
    """Proportional allocation with the largest-remainder method (sums exactly to ``k``)."""
    total = sum(counts.values())
    if total == 0 or k <= 0:
        return dict.fromkeys(counts, 0)
    exact = {s: n * k / total for s, n in counts.items()}
    alloc = {s: min(floor(v), counts[s]) for s, v in exact.items()}
    remaining = k - sum(alloc.values())
    # Ties broken by stratum key so allocation is itself deterministic.
    for s in sorted(counts, key=lambda s: (-(exact[s] - floor(exact[s])), s)):
        if remaining <= 0:
            break
        if alloc[s] < counts[s]:
            alloc[s] += 1
            remaining -= 1
    return alloc


def select(candidates: list[Candidate], spec: SamplingSpec) -> tuple[set[int], dict[str, object]]:
    """Indices to keep plus a summary (sizes per stratum) for the import report."""
    population = len(candidates)
    k = target_size(spec, population)
    if not spec.stratify_by:
        chosen = sorted(candidates, key=lambda c: (c.rank, c.index))[:k]
        return {c.index for c in chosen}, {"population": population, "selected": len(chosen)}

    groups: dict[tuple[str, ...], list[Candidate]] = defaultdict(list)
    for c in candidates:
        groups[c.stratum].append(c)
    alloc = allocate({s: len(g) for s, g in groups.items()}, k)
    keep: set[int] = set()
    strata: dict[str, dict[str, int]] = {}
    for s, group in groups.items():
        picked = sorted(group, key=lambda c: (c.rank, c.index))[: alloc[s]]
        keep.update(c.index for c in picked)
        strata[" / ".join(s)] = {"population": len(group), "selected": len(picked)}
    return keep, {"population": population, "selected": len(keep), "strata": strata}
