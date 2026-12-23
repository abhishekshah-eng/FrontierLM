from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.time import utcnow
from frontierlm.modules.dataset_imports.models import DatasetImport, ImportStatus
from frontierlm.modules.datasets.models import Dataset


class ImportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, import_id: uuid.UUID) -> DatasetImport | None:
        return await self.session.get(DatasetImport, import_id)

    async def list(
        self, *, q: str | None = None, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> tuple[Sequence[DatasetImport], int]:
        stmt = select(DatasetImport)
        if q:
            like = f"%{q.lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(DatasetImport.name).like(like),
                    func.lower(DatasetImport.source_type).like(like),
                )
            )
        if status:
            stmt = stmt.where(DatasetImport.status == status)
        total = await self.session.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await self.session.scalars(
                stmt.order_by(DatasetImport.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()
        return rows, int(total or 0)

    async def claim(self, import_id: uuid.UUID, owner: str, lease_seconds: int) -> DatasetImport | None:
        """Atomically move QUEUED → PROCESSING (or steal an expired lease)."""
        now = utcnow()
        res = await self.session.execute(
            update(DatasetImport)
            .where(
                DatasetImport.id == import_id,
                or_(
                    DatasetImport.status == ImportStatus.QUEUED,
                    (DatasetImport.status == ImportStatus.PROCESSING)
                    & (DatasetImport.lease_expires_at < now),
                ),
            )
            .values(
                status=ImportStatus.PROCESSING,
                lease_owner=owner,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                attempts=DatasetImport.attempts + 1,
                started_at=func.coalesce(DatasetImport.started_at, now),
                error=None,
                error_code=None,
            )
            .returning(DatasetImport.id)
        )
        if res.scalar_one_or_none() is None:
            return None
        return await self.session.get(DatasetImport, import_id, populate_existing=True)

    async def heartbeat(
        self, import_id: uuid.UUID, owner: str, lease_seconds: int, progress: dict[str, Any]
    ) -> bool:
        """Extend the lease and store progress. Returns True if cancellation was requested."""
        res = await self.session.execute(
            update(DatasetImport)
            .where(DatasetImport.id == import_id, DatasetImport.lease_owner == owner)
            .values(lease_expires_at=utcnow() + timedelta(seconds=lease_seconds), progress=progress)
            .returning(DatasetImport.cancel_requested)
        )
        row = res.scalar_one_or_none()
        return bool(row) if row is not None else True  # lease lost → stop

    async def unique_slug(self, base: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:80] or "dataset"
        candidate, n = slug, 1
        while await self.session.scalar(select(Dataset.id).where(Dataset.slug == candidate)):
            n += 1
            candidate = f"{slug}-{n}"
        return candidate
