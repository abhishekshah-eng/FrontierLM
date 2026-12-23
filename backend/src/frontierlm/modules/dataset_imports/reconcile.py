"""Recover imports whose worker died (expired lease) or whose queue message was lost."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from frontierlm.core.config import get_settings
from frontierlm.core.logging import get_logger
from frontierlm.core.time import utcnow
from frontierlm.db.session import session_scope
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.modules.dataset_imports.models import DatasetImport, ImportStatus

log = get_logger(__name__)
STALE_QUEUED = timedelta(minutes=10)
STALE_INSPECTING = timedelta(minutes=30)


async def reconcile_imports() -> int:
    settings = get_settings()
    now = utcnow()
    republish: list[tuple[str, str]] = []
    async with session_scope() as s:
        expired = (
            await s.scalars(
                select(DatasetImport).where(
                    DatasetImport.status == ImportStatus.PROCESSING, DatasetImport.lease_expires_at < now
                )
            )
        ).all()
        for imp in expired:
            if imp.attempts >= settings.import_max_attempts:
                imp.status = ImportStatus.FAILED
                imp.error, imp.error_code = "Worker stopped responding too many times", "worker_lost"
                imp.finished_at = now
            else:
                imp.status = ImportStatus.QUEUED
                imp.lease_owner = None
                republish.append(("run_import", str(imp.id)))
        stale = (
            await s.scalars(
                select(DatasetImport).where(
                    (
                        (DatasetImport.status == ImportStatus.QUEUED)
                        & (DatasetImport.updated_at < now - STALE_QUEUED)
                    )
                    | (
                        (DatasetImport.status == ImportStatus.INSPECTING)
                        & (DatasetImport.updated_at < now - STALE_INSPECTING)
                    )
                )
            )
        ).all()
        for imp in stale:
            republish.append(
                ("run_import" if imp.status == ImportStatus.QUEUED else "inspect_import", str(imp.id))
            )
            imp.progress = {**(imp.progress or {}), "requeued_at": now.isoformat()}  # bumps updated_at
    q = get_queue(Queue.INGEST)
    for kind, import_id in republish:
        await q.publish({"type": kind, "import_id": import_id})
    if republish:
        log.info("imports.reconciled", count=len(republish))
    return len(republish)
