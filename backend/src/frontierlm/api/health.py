from __future__ import annotations

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from frontierlm import __version__
from frontierlm.db.session import get_engine
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.infra.redis import get_redis
from frontierlm.infra.storage import get_object_store

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": __version__}


@router.get("/ready")
async def ready(response: Response) -> dict:
    checks: dict[str, bool] = {}
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["postgres"] = True
    except Exception:
        checks["postgres"] = False
    try:
        checks["redis"] = bool(await get_redis().ping())
    except Exception:
        checks["redis"] = False
    checks["object_store"] = await get_object_store().ping()
    ok = all(checks.values())
    response.status_code = 200 if ok else 503
    return {"status": "ready" if ok else "degraded", "checks": checks}


@router.get("/queues")
async def queues() -> dict:
    return {q.value: await get_queue(q).stats() for q in Queue}


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
