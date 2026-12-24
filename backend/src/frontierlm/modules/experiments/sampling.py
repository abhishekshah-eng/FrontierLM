"""Deterministic sample selection for a benchmark protocol (pure, unit-testable)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Protocol

from frontierlm.core.hashing import sha256_hex


class SampleLike(Protocol):
    external_id: str
    subset: str | None
    ordinal: int


def _rank(seed: int, external_id: str) -> str:
    return sha256_hex(f"{seed}:{external_id}")


def select_samples[S: SampleLike](
    samples: Sequence[S],
    *,
    subsets: list[str] | None,
    max_per_subset: int | None,
    max_total: int | None,
    seed: int,
) -> list[S]:
    """Filter by subset, then take a seeded pseudo-random but reproducible subset.

    The same (dataset version, protocol) always yields the same samples, on any machine.
    """
    pool = [s for s in samples if subsets is None or s.subset in set(subsets)]
    if max_per_subset is not None:
        grouped: dict[str | None, list[S]] = defaultdict(list)
        for s in pool:
            grouped[s.subset].append(s)
        pool = [
            s
            for group in grouped.values()
            for s in sorted(group, key=lambda x: _rank(seed, x.external_id))[:max_per_subset]
        ]
    if max_total is not None and len(pool) > max_total:
        pool = sorted(pool, key=lambda x: _rank(seed, x.external_id))[:max_total]
    return sorted(pool, key=lambda s: (s.subset or "", s.ordinal, s.external_id))  # ordinals repeat per split
