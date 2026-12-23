from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.schemas import Page
from frontierlm.db.session import get_session
from frontierlm.modules.datasets.loaders import LOADERS
from frontierlm.modules.datasets.repository import DatasetRepository
from frontierlm.modules.datasets.schemas import (
    DatasetImportRequest,
    DatasetOut,
    DatasetSampleOut,
    DatasetVersionOut,
    LoaderOut,
)
from frontierlm.modules.datasets.service import DatasetService

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.get("/loaders", response_model=list[LoaderOut])
async def list_loaders() -> list[dict]:
    return [loader.describe() for loader in LOADERS.values()]


@router.get("", response_model=list[DatasetOut])
async def list_datasets(session: AsyncSession = Depends(get_session)):
    return await DatasetRepository(session).list()


@router.post("/import", response_model=DatasetVersionOut, status_code=status.HTTP_202_ACCEPTED)
async def import_dataset(body: DatasetImportRequest, session: AsyncSession = Depends(get_session)):
    return await DatasetService(session).request_import(body.loader, body.options)


@router.get("/{slug}", response_model=DatasetOut)
async def get_dataset(slug: str, session: AsyncSession = Depends(get_session)):
    return await DatasetService(session).get_dataset(slug)


@router.get("/{slug}/versions/{version}", response_model=DatasetVersionOut)
async def get_version(slug: str, version: int, session: AsyncSession = Depends(get_session)):
    return await DatasetService(session).get_version(slug, version)


@router.get("/{slug}/versions/{version}/samples", response_model=Page[DatasetSampleOut])
async def list_samples(
    slug: str,
    version: int,
    split: str | None = None,
    subset: str | None = None,
    q: str | None = Query(None, max_length=200, description="Search ID, input or reference text"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    dv = await DatasetService(session).get_version(slug, version)
    rows, total = await DatasetRepository(session).list_samples(
        dv.id, split=split, subset=subset, q=q, limit=limit, offset=offset
    )
    return Page[DatasetSampleOut](
        items=[DatasetSampleOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset
    )
