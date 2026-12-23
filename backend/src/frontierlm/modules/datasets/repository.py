from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Text, cast, delete, func, insert, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frontierlm.modules.datasets.models import (
    Dataset,
    DatasetSample,
    DatasetVersion,
    DatasetVersionStatus,
)


class DatasetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list(self) -> Sequence[Dataset]:
        stmt = select(Dataset).options(selectinload(Dataset.versions)).order_by(Dataset.name)
        return (await self.session.scalars(stmt)).all()

    async def get_by_slug(self, slug: str) -> Dataset | None:
        stmt = select(Dataset).options(selectinload(Dataset.versions)).where(Dataset.slug == slug)
        return await self.session.scalar(stmt)

    async def get_version(self, version_id: uuid.UUID) -> DatasetVersion | None:
        stmt = (
            select(DatasetVersion)
            .options(selectinload(DatasetVersion.dataset))
            .where(DatasetVersion.id == version_id)
        )
        return await self.session.scalar(stmt)

    async def get_version_by_number(self, dataset_id: uuid.UUID, version: int) -> DatasetVersion | None:
        return await self.session.scalar(
            select(DatasetVersion).where(
                DatasetVersion.dataset_id == dataset_id, DatasetVersion.version == version
            )
        )

    async def latest_ready_version(self, dataset_id: uuid.UUID) -> DatasetVersion | None:
        return await self.session.scalar(
            select(DatasetVersion)
            .where(
                DatasetVersion.dataset_id == dataset_id,
                DatasetVersion.status == DatasetVersionStatus.READY,
            )
            .order_by(DatasetVersion.version.desc())
            .limit(1)
        )

    async def find_by_checksum(self, dataset_id: uuid.UUID, checksum: str) -> DatasetVersion | None:
        return await self.session.scalar(
            select(DatasetVersion).where(
                DatasetVersion.dataset_id == dataset_id, DatasetVersion.checksum == checksum
            )
        )

    async def next_version_number(self, dataset_id: uuid.UUID) -> int:
        current = await self.session.scalar(
            select(func.max(DatasetVersion.version)).where(DatasetVersion.dataset_id == dataset_id)
        )
        return int(current or 0) + 1

    async def insert_samples(
        self,
        version_id: uuid.UUID,
        records: list[dict[str, Any]],
        chunk: int = 2000,
        task_type: str | None = None,
    ) -> None:
        for start in range(0, len(records), chunk):
            rows = [
                {
                    "id": uuid.uuid4(),
                    "dataset_version_id": version_id,
                    "split": r["split"],
                    "ordinal": r["ordinal"],
                    "external_id": r["external_id"],
                    "subset": r["subset"],
                    "category": r["category"],
                    "input": r["input"],
                    "reference": r["reference"],
                    "metadata": r["metadata"],
                    "task_type": task_type,
                }
                for r in records[start : start + chunk]
            ]
            await self.session.execute(insert(DatasetSample.__table__), rows)

    async def delete_samples(self, version_id: uuid.UUID) -> None:
        await self.session.execute(
            delete(DatasetSample).where(DatasetSample.dataset_version_id == version_id)
        )

    async def list_samples(
        self,
        version_id: uuid.UUID,
        *,
        split: str | None = None,
        subset: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[Sequence[DatasetSample], int]:
        conds = [DatasetSample.dataset_version_id == version_id]
        if q:
            like = f"%{q}%"
            conds.append(
                or_(
                    DatasetSample.external_id.ilike(like),
                    cast(DatasetSample.input, Text).ilike(like),
                    cast(DatasetSample.reference, Text).ilike(like),
                )
            )
        if split:
            conds.append(DatasetSample.split == split)
        if subset:
            conds.append(DatasetSample.subset == subset)
        total = await self.session.scalar(select(func.count()).select_from(DatasetSample).where(*conds))
        rows = (
            await self.session.scalars(
                select(DatasetSample)
                .where(*conds)
                .order_by(DatasetSample.split, DatasetSample.ordinal)
                .limit(limit)
                .offset(offset)
            )
        ).all()
        return rows, int(total or 0)
