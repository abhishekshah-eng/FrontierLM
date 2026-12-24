"""``collection.yaml``: the collection's hierarchy, written after every import and on demand.

Built from the database (datasets, their parents, the files each one owns and the assets each one
uses), so it can be regenerated at any time and always matches what was imported. It is stored
next to the collection in the object store, never inside the uploaded ZIP:

    frontierlm_collection: 1
    collection: {id, slug, name, root, source, generated_at}
    datasets:
      - {id, key, slug, name, path, parent, root, version, records,
         jsonl_files: [{name, path, split, records, size, sha256}],
         assets: {files, bytes, folders: [{path, files, bytes}]},
         uses_assets_from: [{dataset, files}]}
    shared: {files, bytes, folders}      # files no dataset owns

A ZIP may bring its own ``collection.yaml`` (one exported earlier): its dataset names, split names
and inclusions are applied to the detected structure (see ``apply_manifest``).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

import yaml
from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.modules.datasets.models import (
    AssetReference,
    Dataset,
    DatasetCollection,
    DatasetFile,
    DatasetVersion,
    DatasetVersionStatus,
)

FILE_NAME = "collection.yaml"
MARKER = "frontierlm_collection"
MAX_FOLDERS = 200


def manifest_key(slug: str) -> str:
    return f"collections/{slug}/{FILE_NAME}"


def _join(root: str | None, rel: str) -> str:
    return "/".join(p for p in ((root or ""), rel) if p)


async def build_manifest(s: AsyncSession, collection_id: uuid.UUID) -> dict[str, Any]:
    col = await s.get(DatasetCollection, collection_id)
    if col is None:
        raise LookupError(f"collection {collection_id} not found")
    datasets = list(
        (
            await s.scalars(
                select(Dataset).where(Dataset.collection_id == col.id).order_by(Dataset.collection_path)
            )
        ).all()
    )
    ids = [d.id for d in datasets]
    key_of = {d.id: str((d.source or {}).get("key") or d.slug) for d in datasets}

    latest: dict[uuid.UUID, DatasetVersion] = {}
    for dv in (
        await s.scalars(
            select(DatasetVersion)
            .where(DatasetVersion.dataset_id.in_(ids), DatasetVersion.status == DatasetVersionStatus.READY)
            .order_by(DatasetVersion.version)
        )
    ).all():
        latest[dv.dataset_id] = dv  # highest ready version wins

    jsonl: dict[uuid.UUID | None, list[DatasetFile]] = defaultdict(list)
    for f in (
        await s.scalars(
            select(DatasetFile)
            .where(DatasetFile.collection_id == col.id, DatasetFile.role == "data")
            .order_by(DatasetFile.path)
        )
    ).all():
        jsonl[f.dataset_id].append(f)

    # owned non-JSONL files, per dataset and folder (relative to the dataset's folder)
    folders: dict[uuid.UUID | None, list[tuple[str, int, int]]] = defaultdict(list)
    for ds_id, folder, n, size in await s.execute(
        select(
            DatasetFile.dataset_id,
            DatasetFile.dir,
            func.count(),
            func.coalesce(func.sum(DatasetFile.size), 0),
        )
        .where(DatasetFile.collection_id == col.id, DatasetFile.role.notin_(["data", "ignored"]))
        .group_by(DatasetFile.dataset_id, DatasetFile.dir)
        .order_by(DatasetFile.dir)
    ):
        folders[ds_id].append((folder, int(n), int(size)))

    # assets a dataset's records use that another dataset (or nobody) owns
    users: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    version_ids = [v.id for v in latest.values()]
    if version_ids:
        rows = await s.execute(
            select(DatasetVersion.dataset_id, DatasetFile.dataset_id, func.count(distinct(DatasetFile.path)))
            .select_from(AssetReference)
            .join(DatasetVersion, DatasetVersion.id == AssetReference.dataset_version_id)
            .join(
                DatasetFile,
                (DatasetFile.collection_id == col.id) & (DatasetFile.path == AssetReference.path),
            )
            .where(
                AssetReference.dataset_version_id.in_(version_ids),
                DatasetFile.dataset_id.is_distinct_from(DatasetVersion.dataset_id),
            )
            .group_by(DatasetVersion.dataset_id, DatasetFile.dataset_id)
        )
        for user, owner, n in rows:
            users[user].append(
                {"dataset": key_of.get(owner, "shared") if owner else "shared", "files": int(n)}
            )

    def asset_block(ds_id: uuid.UUID | None, root: str | None) -> dict[str, Any]:
        fs = folders.get(ds_id, [])
        block: dict[str, Any] = {
            "files": sum(n for _, n, _ in fs),
            "bytes": sum(b for _, _, b in fs),
            "folders": [
                {"path": _join(root, rel) or ".", "files": n, "bytes": b} for rel, n, b in fs[:MAX_FOLDERS]
            ],
        }
        if len(fs) > MAX_FOLDERS:
            block["folders_truncated"] = len(fs) - MAX_FOLDERS
        return block

    out_datasets = []
    for d in datasets:
        cur = latest.get(d.id)
        files_meta = {f["path"]: f for f in ((cur.import_options or {}).get("files") or [])} if cur else {}
        splits = dict(cur.splits or {}) if cur else {}
        out_datasets.append(
            {
                "id": str(d.id),
                "key": key_of[d.id],
                "slug": d.slug,
                "name": d.name,
                "path": d.collection_path or "",
                "parent": key_of.get(d.parent_id) if d.parent_id else None,
                "parent_id": str(d.parent_id) if d.parent_id else None,
                "root": d.parent_id is None and (d.collection_path or "") == (col.root_path or ""),
                "version": cur.version if cur else None,
                "records": cur.num_samples if cur else 0,
                "jsonl_files": [
                    {
                        "name": f.name,
                        "path": f.path,
                        "split": (files_meta.get(f.path) or {}).get("split"),
                        "records": splits.get((files_meta.get(f.path) or {}).get("split") or ""),
                        "size": f.size,
                        "sha256": f.sha256,
                    }
                    for f in jsonl.get(d.id, [])
                ],
                "assets": asset_block(d.id, d.collection_path),
                "uses_assets_from": sorted(users.get(d.id, []), key=lambda x: (-x["files"], x["dataset"])),
            }
        )
    return {
        MARKER: 1,
        "collection": {
            "id": str(col.id),
            "slug": col.slug,
            "name": col.name,
            "root": col.root_path or "",
            "source": {k: v for k, v in (col.source or {}).items() if k in ("name", "size", "sha256")},
            "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        },
        "datasets": out_datasets,
        "shared": asset_block(None, col.root_path),
    }


def to_yaml(manifest: dict[str, Any]) -> str:
    header = (
        "# FrontierLM collection manifest: the collection's datasets, their parents, the JSONL files\n"
        "# each dataset owns and where its assets live. Generated; edit the collection, then regenerate.\n"
    )
    return header + yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True, width=120)


def apply_manifest(text: str, detected: dict[str, Any]) -> list[str]:
    """Apply a ``collection.yaml`` found in the ZIP to the detected structure: dataset names,
    inclusion and split names, matched by folder and file path. Returns notes for the review."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return [f"collection.yaml in the ZIP couldn't be read ({exc.__class__.__name__}); it was ignored."]
    if not isinstance(doc, dict) or MARKER not in doc or not isinstance(doc.get("datasets"), list):
        return []
    old_root = str((doc.get("collection") or {}).get("root") or "")
    new_root = detected.get("wrapper", "")

    def moved(path: str) -> str:  # the ZIP may have been re-wrapped in another top folder
        if old_root and path.startswith(old_root + "/"):
            path = path[len(old_root) + 1 :]
        elif path == old_root:
            path = ""
        return "/".join(p for p in (new_root, path) if p)

    by_root = {d["root"]: d for d in detected["datasets"]}
    applied = 0
    for entry in doc["datasets"]:
        if not isinstance(entry, dict):
            continue
        target = by_root.get(moved(str(entry.get("path") or "")))
        if target is None:
            continue
        if entry.get("name"):
            target["name"] = str(entry["name"])[:200]
        if entry.get("include") is False:
            target["include"] = False
        by_file = {f["path"]: f for f in target["files"]}
        for jf in entry.get("jsonl_files") or []:
            f = by_file.get(moved(str((jf or {}).get("path") or "")))
            if f and jf.get("split"):
                f["split"] = str(jf["split"])[:180]
            if f and jf.get("include") is False:
                f["include"] = False
        applied += 1
    return [f"Applied collection.yaml from the ZIP to {applied} of {len(doc['datasets'])} datasets."]


async def write_manifest(store: Any, collection_id: uuid.UUID) -> str:
    """(Re)generate the collection's ``collection.yaml`` and store it; returns its object key."""
    from frontierlm.db.session import session_scope

    async with session_scope() as s:
        doc = await build_manifest(s, collection_id)
        key = manifest_key(doc["collection"]["slug"])
    await store.put_bytes(key, to_yaml(doc).encode(), "application/yaml")
    async with session_scope() as s:
        col = await s.get(DatasetCollection, collection_id)
        if col is not None:
            col.manifest_uri = key
    return key
