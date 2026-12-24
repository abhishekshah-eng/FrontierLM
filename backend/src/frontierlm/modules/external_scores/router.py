from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.schemas import Page
from frontierlm.db.session import get_session
from frontierlm.modules.external_scores.schemas import (
    BenchmarkOut,
    BenchmarkPatch,
    CategoryOut,
    ExternalModelOut,
    LabOut,
    LedgerOut,
    LinkBody,
    ManualScoreIn,
    SourceKeyIn,
    SourceOut,
    SourcePatch,
    SyncRunOut,
)
from frontierlm.modules.external_scores.service import ExternalService
from frontierlm.modules.external_scores.sync import dispatch, queue_sync

router = APIRouter(tags=["external scores"])


@router.get("/models/{slug}/ledger", response_model=LedgerOut)
async def model_ledger(slug: str, session: AsyncSession = Depends(get_session)) -> LedgerOut:
    """Results others published for this model, grouped by category, with the best verified row."""
    return await ExternalService(session).ledger(slug)


@router.get("/external/sources", response_model=list[SourceOut])
async def list_sources(session: AsyncSession = Depends(get_session)) -> list[SourceOut]:
    return await ExternalService(session).sources()


@router.patch("/external/sources/{slug}", response_model=list[SourceOut])
async def patch_source(
    slug: str, body: SourcePatch, session: AsyncSession = Depends(get_session)
) -> list[SourceOut]:
    svc = ExternalService(session)
    await svc.patch_source(slug, body)
    return await svc.sources()


@router.post("/external/sources/{slug}/sync", response_model=SyncRunOut, status_code=status.HTTP_202_ACCEPTED)
async def sync_source(slug: str, session: AsyncSession = Depends(get_session)) -> SyncRunOut:
    """Fetch this source now (runs on the control worker)."""
    svc = ExternalService(session)
    run = await queue_sync(session, await svc.source(slug), "manual")
    await session.commit()
    await dispatch(run.id)
    return (await svc.runs(slug, limit=1))[0]


@router.put("/external/sources/{slug}/key", response_model=list[SourceOut])
async def save_source_key(
    slug: str, body: SourceKeyIn, session: AsyncSession = Depends(get_session)
) -> list[SourceOut]:
    """Store the source's API key encrypted (replacing any earlier one) and sync with it straight away."""
    svc = ExternalService(session)
    source = await svc.save_key(slug, body.api_key.get_secret_value())
    run = await queue_sync(session, source, "key saved") if source.enabled else None
    await session.commit()
    if run is not None:
        await dispatch(run.id)
    return await svc.sources()


@router.delete("/external/sources/{slug}/key", response_model=list[SourceOut])
async def remove_source_key(slug: str, session: AsyncSession = Depends(get_session)) -> list[SourceOut]:
    """Forget the stored key; the env var named in the source's config is used again, if set."""
    svc = ExternalService(session)
    await svc.remove_key(slug)
    return await svc.sources()


@router.get("/external/sources/{slug}/runs", response_model=list[SyncRunOut])
async def source_runs(
    slug: str, limit: int = Query(20, ge=1, le=100), session: AsyncSession = Depends(get_session)
) -> list[SyncRunOut]:
    return await ExternalService(session).runs(slug, limit)


@router.get("/external/categories", response_model=list[CategoryOut])
async def categories(session: AsyncSession = Depends(get_session)) -> list[CategoryOut]:
    return await ExternalService(session).categories()


@router.get("/external/labs", response_model=list[LabOut])
async def labs(session: AsyncSession = Depends(get_session)) -> list[LabOut]:
    return await ExternalService(session).labs()


@router.get("/external/benchmarks", response_model=list[BenchmarkOut])
async def benchmarks(
    q: str | None = None, category: str | None = None, session: AsyncSession = Depends(get_session)
) -> list[BenchmarkOut]:
    return await ExternalService(session).benchmarks(q, category)


@router.patch("/external/benchmarks/{key:path}", response_model=BenchmarkOut)
async def patch_benchmark(
    key: str, body: BenchmarkPatch, session: AsyncSession = Depends(get_session)
) -> BenchmarkOut:
    """Edits made here are kept when the catalog is reloaded."""
    return await ExternalService(session).patch_benchmark(key, body)


@router.get("/external/models", response_model=Page[ExternalModelOut])
async def external_models(
    state: str | None = Query(None, pattern="^(linked|unlinked|suggested|ignored)$"),
    source: str | None = None,
    q: str | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Page[ExternalModelOut]:
    items, total = await ExternalService(session).external_models(state, source, q, limit, offset)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.put("/external/models/{external_model_id}/link", status_code=status.HTTP_204_NO_CONTENT)
async def link_model(
    external_model_id: uuid.UUID, body: LinkBody, session: AsyncSession = Depends(get_session)
) -> None:
    await ExternalService(session).link(external_model_id, body)


@router.post("/external/scores", status_code=status.HTTP_201_CREATED)
async def add_score(body: ManualScoreIn, session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    """Add (or update) a result published by a lab, with a link to where it was published."""
    return {"id": str(await ExternalService(session).add_manual(body))}


@router.delete("/external/scores/{score_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_score(score_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> None:
    await ExternalService(session).delete_manual(score_id)
