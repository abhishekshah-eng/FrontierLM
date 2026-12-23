"""Deterministic few-shot exemplar selection.

Rule (MMLU convention): the first ``k`` items of the exemplar split from the same subset,
ordered by ordinal, never including the evaluated sample itself.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.modules.datasets.models import DatasetSample


class FewShotSelector:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._cache: dict[tuple[uuid.UUID, str, str | None], list[DatasetSample]] = {}

    async def _pool(self, version_id: uuid.UUID, split: str, subset: str | None) -> list[DatasetSample]:
        key = (version_id, split, subset)
        if key not in self._cache:
            stmt = (
                select(DatasetSample)
                .where(DatasetSample.dataset_version_id == version_id, DatasetSample.split == split)
                .order_by(DatasetSample.ordinal)
            )
            if subset is not None:
                stmt = stmt.where(DatasetSample.subset == subset)
            self._cache[key] = list((await self.session.scalars(stmt)).all())
        return self._cache[key]

    async def select(
        self,
        *,
        version_id: uuid.UUID,
        sample_id: uuid.UUID,
        subset: str | None,
        split: str | None,
        k: int,
    ) -> list[dict[str, Any]]:
        if k <= 0 or not split:
            return []
        pool = await self._pool(version_id, split, subset)
        chosen = [s for s in pool if s.id != sample_id][:k]
        return [{"input": s.input, "reference": s.reference, "external_id": s.external_id} for s in chosen]
