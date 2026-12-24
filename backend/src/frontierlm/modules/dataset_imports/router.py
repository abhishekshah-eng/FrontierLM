from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.config import get_settings
from frontierlm.core.errors import NotFoundError, ValidationError
from frontierlm.core.schemas import Page
from frontierlm.db.session import get_session
from frontierlm.infra.storage import get_object_store
from frontierlm.modules.dataset_imports.domain import TASKS
from frontierlm.modules.dataset_imports.formats.base import DATA_EXTENSIONS
from frontierlm.modules.dataset_imports.models import DatasetAsset, DatasetImport
from frontierlm.modules.dataset_imports.schemas import (
    FileCreate,
    FileOut,
    ImportConfigIn,
    ImportCreate,
    ImportOut,
    ImportSummary,
    PreviewOut,
    SamplingEstimate,
)
from frontierlm.modules.dataset_imports.service import ImportService
from frontierlm.modules.dataset_imports.sources import huggingface as hf
from frontierlm.modules.dataset_imports.sources.base import SourceError
from frontierlm.modules.dataset_imports.transforms import TRANSFORM_DOCS
from frontierlm.modules.datasets.models import Dataset, DatasetCollection, DatasetVersion

router = APIRouter(prefix="/imports", tags=["dataset-imports"])
assets_router = APIRouter(prefix="/assets", tags=["dataset-imports"])


async def _dataset_refs(
    session: AsyncSession, imports: list[DatasetImport]
) -> dict[uuid.UUID, tuple[str, int]]:
    ids = [i.dataset_version_id for i in imports if i.dataset_version_id]
    if not ids:
        return {}
    rows = await session.execute(
        select(DatasetVersion.id, Dataset.slug, DatasetVersion.version)
        .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(DatasetVersion.id.in_(ids))
    )
    return {r[0]: (r[1], r[2]) for r in rows}


async def _out(session: AsyncSession, imp: DatasetImport) -> ImportOut:
    out = ImportOut.model_validate(imp)
    ref = (
        (await _dataset_refs(session, [imp])).get(imp.dataset_version_id) if imp.dataset_version_id else None
    )
    if ref:
        out.dataset_slug, out.dataset_version = ref
    if imp.collection_id:
        out.collection_slug = await session.scalar(
            select(DatasetCollection.slug).where(DatasetCollection.id == imp.collection_id)
        )
    # Never expose multipart upload ids.
    out.files = [{k: v for k, v in f.items() if k != "upload_id"} for f in imp.files]
    return out


@router.get("/options")
async def import_options() -> dict[str, Any]:
    s = get_settings()
    return {
        "formats": sorted({v for v in DATA_EXTENSIONS.values()}),
        "extensions": sorted(DATA_EXTENSIONS),
        "max_file_bytes": s.import_max_file_bytes,
        "part_bytes": s.import_part_bytes,
        "transforms": [{"op": k, "description": v} for k, v in TRANSFORM_DOCS.items()],
        "task_types": [
            {
                "value": t.value,
                "label": spec.label,
                "description": spec.description,
                "required_input": spec.required_input,
                "required_reference": spec.required_reference,
                "requires_assets": spec.requires_assets,
                "evaluator": spec.default_evaluator,
            }
            for t, spec in TASKS.items()
        ],
    }


@router.get("/huggingface/search")
async def hf_search(q: str = Query(..., min_length=2, max_length=100)) -> list[dict[str, Any]]:
    try:
        return await hf.search(q)
    except SourceError as exc:
        raise ValidationError(str(exc)) from exc


@router.get("/huggingface/describe")
async def hf_describe(repo: str = Query(..., min_length=2, max_length=200)) -> dict[str, Any]:
    try:
        return await hf.describe(repo)
    except SourceError as exc:
        raise ValidationError(str(exc)) from exc


@router.get("", response_model=Page[ImportSummary])
async def list_imports(
    q: str | None = Query(None, max_length=200),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await ImportService(session).repo.list(
        q=q, status=status_filter, limit=limit, offset=offset
    )
    refs = await _dataset_refs(session, list(rows))
    items = []
    for r in rows:
        s = ImportSummary.model_validate(r)
        if r.dataset_version_id in refs:
            s.dataset_slug, s.dataset_version = refs[r.dataset_version_id]
        s.total_rows = (r.inspection or {}).get("total_rows")
        s.rows_written = (r.report or {}).get("rows_written")
        items.append(s)
    return Page[ImportSummary](items=items, total=total, limit=limit, offset=offset)


@router.post("", response_model=ImportOut, status_code=status.HTTP_201_CREATED)
async def create_import(body: ImportCreate, session: AsyncSession = Depends(get_session)):
    return await _out(session, await ImportService(session).create(body))


@router.get("/{import_id}", response_model=ImportOut)
async def get_import(import_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await _out(session, await ImportService(session).get(import_id))


@router.delete("/{import_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_import(import_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> Response:
    await ImportService(session).delete(import_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- uploads (chunked → S3 multipart) ------------------------------------------------------------
@router.post("/{import_id}/files", response_model=FileOut, status_code=status.HTTP_201_CREATED)
async def add_file(import_id: uuid.UUID, body: FileCreate, session: AsyncSession = Depends(get_session)):
    return await ImportService(session).add_file(import_id, body.name, body.size, body.content_type)


@router.put("/{import_id}/files/{file_id}/parts/{part}", status_code=status.HTTP_204_NO_CONTENT)
async def upload_part(
    import_id: uuid.UUID,
    file_id: str,
    part: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Response:
    limit = get_settings().import_part_bytes
    declared = int(request.headers.get("content-length") or 0)
    if declared > limit:
        raise ValidationError(f"parts must be at most {limit} bytes")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise ValidationError(f"parts must be at most {limit} bytes")
    await ImportService(session).upload_part(import_id, file_id, part, bytes(data))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{import_id}/files/{file_id}/complete", response_model=FileOut)
async def complete_file(import_id: uuid.UUID, file_id: str, session: AsyncSession = Depends(get_session)):
    return await ImportService(session).complete_file(import_id, file_id)


@router.delete("/{import_id}/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_file(
    import_id: uuid.UUID, file_id: str, session: AsyncSession = Depends(get_session)
) -> Response:
    await ImportService(session).remove_file(import_id, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{import_id}/inspect", response_model=ImportOut)
async def finish_upload(import_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await _out(session, await ImportService(session).finish_upload(import_id))


# ---- configure / preview / run ---------------------------------------------------------------------
@router.put("/{import_id}/config", response_model=ImportOut)
async def configure(import_id: uuid.UUID, body: ImportConfigIn, session: AsyncSession = Depends(get_session)):
    imp = await ImportService(session).configure(
        import_id, body.mapping, body.sampling, body.validation, body.target, body.collection
    )
    return await _out(session, imp)


@router.post("/{import_id}/preview", response_model=PreviewOut)
async def preview(
    import_id: uuid.UUID,
    mapping: dict[str, Any] | None = Body(None, embed=True),
    dataset: str | None = Body(None, embed=True),
    session: AsyncSession = Depends(get_session),
):
    return await ImportService(session).preview(import_id, mapping, dataset)


@router.post("/{import_id}/collection/recheck", response_model=ImportOut)
async def recheck_collection(
    import_id: uuid.UUID,
    collection: dict[str, Any] = Body(..., embed=True),
    session: AsyncSession = Depends(get_session),
):
    """Save the collection plan and re-check every reference (the archive is not re-read)."""
    return await _out(session, await ImportService(session).recheck_collection(import_id, collection))


@router.get("/{import_id}/archive-file")
async def archive_file(
    import_id: uuid.UUID,
    path: str = Query(..., min_length=1, max_length=2000),
    w: int | None = Query(None, ge=32, le=1024, description="thumbnail width"),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """A file from the uploaded ZIP, for review screens (thumbnails with ?w=)."""
    data, mime = await ImportService(session).archive_file(import_id, path, w)
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/{import_id}/archive-tree")
async def archive_tree(
    import_id: uuid.UUID,
    dir: str = Query("", max_length=2000, description="archive folder to list"),
    q: str | None = Query(None, max_length=200, description="search file paths in every folder"),
    role: str | None = Query(None, pattern=r"^(asset|data|metadata|data_unsupported)$"),
    referenced: bool | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """The uploaded ZIP as it is: one folder's files and sub-folders, with each JSONL's split."""
    return await ImportService(session).archive_tree(import_id, dir, q, role, referenced, limit, offset)


@router.post("/{import_id}/estimate", response_model=SamplingEstimate)
async def estimate(
    import_id: uuid.UUID,
    sampling: dict[str, Any] = Body(..., embed=True),
    session: AsyncSession = Depends(get_session),
):
    svc = ImportService(session)
    imp = await svc.get(import_id)
    try:
        est = svc.estimate(imp, sampling)
    except Exception as exc:
        raise ValidationError(f"invalid sampling: {exc}") from exc
    return SamplingEstimate(population=est["population"], selected=est["selected"], seed=sampling.get("seed"))


@router.post("/{import_id}/start", response_model=ImportOut)
async def start(import_id: uuid.UUID, body: ImportConfigIn, session: AsyncSession = Depends(get_session)):
    imp = await ImportService(session).start(
        import_id, body.mapping, body.sampling, body.validation, body.target, body.collection
    )
    return await _out(session, imp)


@router.post("/{import_id}/retry", response_model=ImportOut)
async def retry(import_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await _out(session, await ImportService(session).retry(import_id))


@router.post("/{import_id}/cancel", response_model=ImportOut)
async def cancel(import_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await _out(session, await ImportService(session).cancel(import_id))


# ---- assets ----------------------------------------------------------------------------------------
@assets_router.get("/{asset_id}/thumb")
async def get_asset_thumb(
    asset_id: uuid.UUID,
    w: int = Query(320, ge=32, le=1024),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """WebP thumbnail, rendered once per width and cached in object storage."""
    import asyncio

    from frontierlm.modules.dataset_imports.thumbs import make_thumbnail, nearest_width

    asset = await session.get(DatasetAsset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    width = nearest_width(w)
    store = get_object_store()
    key = f"thumbs/{asset.sha256[:2]}/{asset.sha256}-{width}.webp"
    headers = {"Cache-Control": "public, max-age=31536000, immutable"}
    if await store.exists(key):
        return Response(await store.get_bytes(key), media_type="image/webp", headers=headers)
    if asset.kind != "image" or asset.size > 60 * 1024**2:
        raise NotFoundError("no thumbnail for this file type")
    thumb = await asyncio.to_thread(make_thumbnail, await store.get_bytes(asset.storage_key), width)
    if thumb is None:
        raise NotFoundError("not a decodable image")
    await store.put_bytes(key, thumb, "image/webp")
    return Response(thumb, media_type="image/webp", headers=headers)


@assets_router.get("/sha256/{sha}")
async def get_asset_by_hash(sha: str, session: AsyncSession = Depends(get_session)) -> StreamingResponse:
    """Resolve the portable ``asset://sha256/<hex>`` references stored in processed records."""
    asset = await session.scalar(select(DatasetAsset).where(DatasetAsset.sha256 == sha.lower()))
    if asset is None:
        raise NotFoundError("asset not found")
    return await get_asset(asset.id, session)


@assets_router.get("/{asset_id}")
async def get_asset(asset_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> StreamingResponse:
    asset = await session.get(DatasetAsset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    body = await get_object_store().open_stream(asset.storage_key)
    return StreamingResponse(
        body.iter_chunks(1 << 16),
        media_type=asset.mime,
        headers={"Cache-Control": "public, max-age=31536000, immutable", "Content-Length": str(asset.size)},
    )
