"""Dataset Management: collections, a dataset's file hierarchy, the reference map, and export.

Files are browsed by their original folder structure (relative to the dataset root) while the bytes
come from content-addressed storage. Processed records hold portable ``asset://sha256/<hex>``
references; export turns them into URLs for the environment that serves the request.
"""

from __future__ import annotations

import asyncio
import re
import uuid
import zlib
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import NotFoundError
from frontierlm.core.schemas import ORMModel, Page
from frontierlm.db.session import get_session
from frontierlm.infra.storage import get_object_store
from frontierlm.modules.dataset_imports.models import DatasetAsset
from frontierlm.modules.datasets.models import (
    AssetReference,
    Dataset,
    DatasetCollection,
    DatasetFile,
    DatasetVersion,
    DatasetVersionStatus,
)
from frontierlm.modules.datasets.service import DatasetService

collections_router = APIRouter(prefix="/collections", tags=["datasets"])
explorer_router = APIRouter(prefix="/datasets", tags=["datasets"])

ASSET_URI = re.compile(rb"asset://sha256/([0-9a-f]{64})")


# ---- schemas ----------------------------------------------------------------------------------------
class CollectionVersionOut(BaseModel):
    version: int
    status: str
    num_samples: int
    splits: dict[str, Any]
    subsets: dict[str, Any]


class CollectionFileOut(BaseModel):
    """A JSONL file a dataset owns (its own folder only), shown by its original file name."""

    name: str
    path: str
    split: str | None
    records: int | None


class CollectionDatasetOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    task_type: str
    modality: str
    root: str | None
    key: str | None = None
    parent_id: uuid.UUID | None = None
    is_root: bool = False
    files: list[CollectionFileOut] = []
    versions: list[CollectionVersionOut]


class CollectionOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str
    created_at: datetime
    import_id: uuid.UUID | None
    source: dict[str, Any]
    summary: dict[str, Any]
    root_path: str | None = None
    manifest_uri: str | None = None
    datasets: list[CollectionDatasetOut]


class FileOut(ORMModel):
    id: uuid.UUID
    path: str
    rel_path: str
    dir: str
    name: str
    role: str
    note: str | None
    size: int
    sha256: str | None
    kind: str | None
    mime: str | None
    asset_id: uuid.UUID | None
    ref_count: int


class FolderOut(BaseModel):
    dir: str
    name: str
    files: int
    bytes: int
    referenced: int


class FilesPage(Page[FileOut]):
    dir: str
    folders: list[FolderOut]
    totals: dict[str, int]


class ReferenceOut(ORMModel):
    id: uuid.UUID
    reference: str
    record_dir: str
    status: str
    method: str
    path: str | None
    sha256: str | None
    asset_id: uuid.UUID | None
    candidates: list[Any]
    hint: str | None
    occurrences: int


class ReferencesPage(Page[ReferenceOut]):
    by_status: dict[str, int]


# ---- collections --------------------------------------------------------------------------------------
async def _collection_out(session: AsyncSession, col: DatasetCollection) -> CollectionOut:
    datasets = (
        await session.scalars(
            select(Dataset)
            .where(Dataset.collection_id == col.id)
            .order_by(Dataset.collection_path, Dataset.name)
        )
    ).all()
    versions = (
        await session.scalars(
            select(DatasetVersion)
            .where(DatasetVersion.dataset_id.in_([d.id for d in datasets]))
            .order_by(DatasetVersion.version.desc())
        )
    ).all()
    by_ds: dict[uuid.UUID, list[DatasetVersion]] = {}
    for v in versions:
        by_ds.setdefault(v.dataset_id, []).append(v)
    return CollectionOut(
        id=col.id,
        slug=col.slug,
        name=col.name,
        description=col.description,
        created_at=col.created_at,
        import_id=col.import_id,
        source=col.source,
        summary=col.summary,
        root_path=col.root_path,
        manifest_uri=col.manifest_uri,
        datasets=[
            CollectionDatasetOut(
                id=d.id,
                slug=d.slug,
                name=d.name,
                task_type=d.task_type,
                modality=d.modality,
                root=d.collection_path,
                key=(d.source or {}).get("key"),
                parent_id=d.parent_id,
                is_root=bool((d.source or {}).get("is_root"))
                or (d.parent_id is None and d.collection_path == col.root_path),
                files=_own_files(by_ds.get(d.id, [])),
                versions=[
                    CollectionVersionOut(
                        version=v.version,
                        status=v.status.value,
                        num_samples=v.num_samples,
                        splits=v.splits,
                        subsets=v.subsets,
                    )
                    for v in by_ds.get(d.id, [])
                ],
            )
            for d in datasets
        ],
    )


def _own_files(versions: list[DatasetVersion]) -> list[CollectionFileOut]:
    """The JSONL files of a dataset's latest ready version (its own folder only)."""
    ready = [v for v in versions if v.status == DatasetVersionStatus.READY]
    if not ready:
        return []
    v = ready[0]
    return [
        CollectionFileOut(
            name=str(f.get("path", "")).rsplit("/", 1)[-1],
            path=str(f.get("path", "")),
            split=f.get("split"),
            records=(v.splits or {}).get(f.get("split") or ""),
        )
        for f in (v.import_options or {}).get("files") or []
    ]


@collections_router.get("", response_model=list[CollectionOut])
async def list_collections(session: AsyncSession = Depends(get_session)) -> list[CollectionOut]:
    cols = (
        await session.scalars(select(DatasetCollection).order_by(DatasetCollection.created_at.desc()))
    ).all()
    return [await _collection_out(session, c) for c in cols]


@collections_router.get("/{slug}", response_model=CollectionOut)
async def get_collection(slug: str, session: AsyncSession = Depends(get_session)) -> CollectionOut:
    col = await session.scalar(select(DatasetCollection).where(DatasetCollection.slug == slug))
    if col is None:
        raise NotFoundError(f"Collection '{slug}' not found")
    return await _collection_out(session, col)


@collections_router.get("/{slug}/manifest")
async def get_manifest(
    slug: str,
    download: bool = False,
    session: AsyncSession = Depends(get_session),
) -> Response:
    """``collection.yaml``, generated from the current state of the collection."""
    from frontierlm.modules.dataset_imports.collection.manifest import FILE_NAME, build_manifest, to_yaml

    col = await session.scalar(select(DatasetCollection).where(DatasetCollection.slug == slug))
    if col is None:
        raise NotFoundError(f"Collection '{slug}' not found")
    text = to_yaml(await build_manifest(session, col.id))
    headers = {"Content-Disposition": f'attachment; filename="{slug}-{FILE_NAME}"'} if download else {}
    return Response(text, media_type="application/yaml; charset=utf-8", headers=headers)


@collections_router.post("/{slug}/manifest")
async def regenerate_manifest(slug: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Regenerate and store ``collection.yaml`` (e.g. after the collection's datasets changed)."""
    from frontierlm.modules.dataset_imports.collection.manifest import write_manifest

    col = await session.scalar(select(DatasetCollection).where(DatasetCollection.slug == slug))
    if col is None:
        raise NotFoundError(f"Collection '{slug}' not found")
    await session.commit()  # the writer uses its own sessions
    key = await write_manifest(get_object_store(), col.id)
    return {"manifest_uri": key}


class TreeFolderOut(BaseModel):
    path: str
    name: str
    files: int
    bytes: int
    data_files: int
    dataset: dict[str, Any] | None = None  # set when this folder is a dataset's folder


class TreeFileOut(BaseModel):
    path: str
    name: str
    role: str
    size: int
    kind: str | None
    mime: str | None
    sha256: str | None
    asset_id: uuid.UUID | None
    ref_count: int
    dataset_id: uuid.UUID | None


class CollectionTreeOut(Page[TreeFileOut]):
    dir: str
    root: str
    folders: list[TreeFolderOut]
    here: dict[str, Any] | None  # the dataset whose folder this is, if any


@collections_router.get("/{slug}/files", response_model=CollectionTreeOut)
async def collection_tree(
    slug: str,
    dir: str | None = Query(
        None, max_length=2000, description="archive folder; default: the collection root"
    ),
    q: str | None = Query(None, max_length=200, description="search file paths in every folder"),
    role: str | None = Query(None, pattern=r"^(asset|data|metadata|data_unsupported)$"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> CollectionTreeOut:
    """The collection's original folder hierarchy: one folder's files and sub-folders, with the
    dataset each dataset folder holds."""
    col = await session.scalar(select(DatasetCollection).where(DatasetCollection.slug == slug))
    if col is None:
        raise NotFoundError(f"Collection '{slug}' not found")
    root = col.root_path or ""
    folder = (dir if dir is not None else root).strip("/")
    prefix = folder + "/" if folder else ""
    base = [DatasetFile.collection_id == col.id, DatasetFile.role != "ignored"]
    rest = func.substr(DatasetFile.path, len(prefix) + 1)
    filters = list(base)
    if q:
        filters.append(DatasetFile.path.ilike(_like(q), escape="\\"))
    else:
        if prefix:
            filters.append(func.substr(DatasetFile.path, 1, len(prefix)) == prefix)
        filters.append(func.strpos(rest, "/") == 0)
    if role:
        filters.append(DatasetFile.role == role)
    total = int(await session.scalar(select(func.count()).select_from(DatasetFile).where(*filters)) or 0)
    rows = (
        await session.scalars(
            select(DatasetFile).where(*filters).order_by(DatasetFile.path).limit(limit).offset(offset)
        )
    ).all()

    datasets = (await session.scalars(select(Dataset).where(Dataset.collection_id == col.id))).all()

    def brief(d: Dataset) -> dict[str, Any]:
        return {"id": str(d.id), "slug": d.slug, "name": d.name, "is_root": d.parent_id is None}

    by_path = {d.collection_path or "": d for d in datasets}
    folders: list[TreeFolderOut] = []
    if not q:
        child = func.split_part(rest, "/", 1)
        grouped = await session.execute(
            select(
                child,
                func.count(),
                func.coalesce(func.sum(DatasetFile.size), 0),
                func.count().filter(DatasetFile.role == "data"),
            )
            .where(*base, *([func.substr(DatasetFile.path, 1, len(prefix)) == prefix] if prefix else []))
            .where(func.strpos(rest, "/") > 0)
            .group_by(child)
            .order_by(child)
        )
        for name, n, size, data in grouped:
            path = prefix + name
            ds = by_path.get(path)
            folders.append(
                TreeFolderOut(
                    path=path,
                    name=name,
                    files=int(n),
                    bytes=int(size),
                    data_files=int(data),
                    dataset=brief(ds) if ds else None,
                )
            )
    here = by_path.get(folder)
    return CollectionTreeOut(
        items=[TreeFileOut.model_validate(r, from_attributes=True) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
        dir=folder,
        root=root,
        folders=folders,
        here=brief(here) if here else None,
    )


# ---- files -----------------------------------------------------------------------------------------------
def _like(text: str) -> str:
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@explorer_router.get("/{slug}/files", response_model=FilesPage)
async def list_files(
    slug: str,
    dir: str = Query("", max_length=2000, description="folder relative to the dataset root"),
    q: str | None = Query(None, max_length=200, description="search the path (all folders)"),
    role: str | None = Query(None, pattern=r"^(asset|data|metadata|data_unsupported|ignored)$"),
    referenced: bool | None = None,
    kind: str | None = Query(None, max_length=20),
    limit: int = Query(60, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> FilesPage:
    ds = await DatasetService(session).get_dataset(slug)
    folder = dir.strip("/")
    base = [DatasetFile.dataset_id == ds.id]
    filters = list(base)
    if q:
        filters.append(DatasetFile.rel_path.ilike(_like(q), escape="\\"))
    else:
        filters.append(DatasetFile.dir == folder)
    if role:
        filters.append(DatasetFile.role == role)
    if referenced is not None:
        filters.append(DatasetFile.ref_count > 0 if referenced else DatasetFile.ref_count == 0)
    if kind:
        filters.append(DatasetFile.kind == kind)
    total = int(await session.scalar(select(func.count()).select_from(DatasetFile).where(*filters)) or 0)
    rows = (
        await session.scalars(
            select(DatasetFile).where(*filters).order_by(DatasetFile.rel_path).limit(limit).offset(offset)
        )
    ).all()

    # Immediate sub-folders of ``folder`` with recursive counts (one grouped query over folders).
    grouped = await session.execute(
        select(
            DatasetFile.dir,
            func.count(),
            func.coalesce(func.sum(DatasetFile.size), 0),
            func.count().filter(DatasetFile.ref_count > 0),
        )
        .where(*base)
        .group_by(DatasetFile.dir)
    )
    prefix = folder + "/" if folder else ""
    children: dict[str, list[int]] = {}
    totals = {"files": 0, "bytes": 0, "referenced": 0}
    for d, n, size, refd in grouped:
        totals["files"] += n
        totals["bytes"] += int(size)
        totals["referenced"] += refd
        if q or not d.startswith(prefix) or d == folder:
            continue
        child = prefix + d[len(prefix) :].split("/", 1)[0]
        acc = children.setdefault(child, [0, 0, 0])
        acc[0] += n
        acc[1] += int(size)
        acc[2] += refd
    folders = [
        FolderOut(dir=k, name=k.rsplit("/", 1)[-1], files=v[0], bytes=v[1], referenced=v[2])
        for k, v in sorted(children.items())
    ]
    return FilesPage(
        items=[FileOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
        dir=folder,
        folders=folders,
        totals=totals,
    )


# ---- references --------------------------------------------------------------------------------------
@explorer_router.get("/{slug}/versions/{version}/references", response_model=ReferencesPage)
async def list_references(
    slug: str,
    version: int,
    status: str | None = Query(None, max_length=30),
    q: str | None = Query(None, max_length=200),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> ReferencesPage:
    dv = await DatasetService(session).get_version(slug, version)
    base = [AssetReference.dataset_version_id == dv.id]
    filters = list(base)
    if status == "problems":
        filters.append(AssetReference.status.in_(("ambiguous", "not_found")))
    elif status:
        filters.append(AssetReference.status == status)
    if q:
        filters.append(
            or_(
                AssetReference.reference.ilike(_like(q), escape="\\"),
                cast(AssetReference.path, Text).ilike(_like(q), escape="\\"),
            )
        )
    counts = {
        s: int(n)
        for s, n in await session.execute(
            select(AssetReference.status, func.sum(AssetReference.occurrences))
            .where(*base)
            .group_by(AssetReference.status)
        )
    }
    total = int(await session.scalar(select(func.count()).select_from(AssetReference).where(*filters)) or 0)
    rows = (
        await session.scalars(
            select(AssetReference)
            .where(*filters)
            .order_by(AssetReference.status, AssetReference.reference)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return ReferencesPage(
        items=[ReferenceOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
        by_status=counts,
    )


# ---- export --------------------------------------------------------------------------------------------
@explorer_router.get("/{slug}/versions/{version}/export.jsonl")
async def export_jsonl(
    slug: str,
    version: int,
    request: Request,
    urls: Literal["api", "s3", "asset"] = Query("api", description="how asset references are written"),
    split: str | None = Query(None, max_length=50),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    """The processed JSONL of a collection dataset, with asset references as current URLs."""
    dv = await DatasetService(session).get_version(slug, version)
    if dv.status != DatasetVersionStatus.READY or not dv.storage_uri:
        raise NotFoundError("version is not ready")
    files = dv.import_options.get("files") or []
    if dv.import_options.get("source_type") != "collection" or not files:
        raise NotFoundError("export is available for datasets imported from a ZIP collection")
    ds = await session.get(Dataset, dv.dataset_id)
    root = (ds.collection_path if ds else "") or ""
    store = get_object_store()
    prefix = store.key_from_uri(dv.storage_uri)
    api_base = str(request.base_url).rstrip("/") + "/api/v1/assets/sha256/"
    keys: dict[bytes, bytes] = {}

    async def s3_url(sha: bytes) -> bytes:
        if sha not in keys:
            key = await session.scalar(
                select(DatasetAsset.storage_key).where(DatasetAsset.sha256 == sha.decode())
            )
            keys[sha] = store.uri(key).encode() if key else b"asset://sha256/" + sha
        return keys[sha]

    async def rewrite(line: bytes) -> bytes:
        if urls == "asset":
            return line
        out, last = [], 0
        for m in ASSET_URI.finditer(line):
            out.append(line[last : m.start()])
            out.append(api_base.encode() + m.group(1) if urls == "api" else await s3_url(m.group(1)))
            last = m.end()
        out.append(line[last:])
        return b"".join(out)

    async def body() -> AsyncIterator[bytes]:
        for f in files:
            if split and f.get("split") != split:
                continue
            path = f["path"]
            rel = path[len(root) + 1 :] if root and path.startswith(root + "/") else path
            key = f"{prefix}/processed/{rel}" + ("" if rel.endswith(".gz") else ".gz")
            stream = await store.open_stream(key)
            dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
            pending = b""
            chunks = stream.iter_chunks(1 << 16)
            while (chunk := await asyncio.to_thread(next, chunks, None)) is not None:
                pending += dec.decompress(chunk)
                *lines, pending = pending.split(b"\n")
                for ln in lines:
                    if ln:
                        yield await rewrite(ln) + b"\n"
            pending += dec.flush()
            if pending.strip():
                yield await rewrite(pending) + b"\n"

    filename = f"{slug}-v{version}{'-' + split if split else ''}.jsonl"
    return StreamingResponse(
        body(),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
