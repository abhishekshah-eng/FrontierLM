"""Worker job: read a source, profile it, and propose a mapping recipe."""

from __future__ import annotations

import asyncio
import shutil
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from frontierlm.core.config import get_settings
from frontierlm.core.logging import get_logger
from frontierlm.db.session import session_scope
from frontierlm.infra.storage import ObjectStore, get_object_store
from frontierlm.modules.dataset_imports.assets import sniff
from frontierlm.modules.dataset_imports.formats import DataFile, FormatError, iter_batches
from frontierlm.modules.dataset_imports.inspection import describe_schema, suggest_mapping
from frontierlm.modules.dataset_imports.models import DatasetImport, ImportStatus, SourceType
from frontierlm.modules.dataset_imports.normalizer import jsonable
from frontierlm.modules.dataset_imports.sources import huggingface as hf
from frontierlm.modules.dataset_imports.sources.base import Materialized, SourceError
from frontierlm.modules.dataset_imports.sources.dataset_version import identity_mapping, version_batches
from frontierlm.modules.dataset_imports.sources.upload import materialize_upload
from frontierlm.modules.dataset_imports.sources.url import materialize_url
from frontierlm.modules.datasets.models import DatasetVersion

log = get_logger(__name__)

PROFILE_ROWS = 2000
PREVIEW_ROWS = 100
BIG_FILE = 256 * 1024**2


def preview_safe(row: dict[str, Any]) -> dict[str, Any]:
    """JSON-safe copy of a row; binary media replaced by a small descriptor."""

    def conv(v: Any) -> Any:
        if isinstance(v, (bytes, bytearray, memoryview)):
            b = bytes(v)
            kind = sniff(b[:32])
            return {"__binary__": len(b), "mime": kind[1] if kind else None}
        if isinstance(v, dict) and isinstance(v.get("bytes"), (bytes, bytearray)):
            b = bytes(v["bytes"])
            kind = sniff(b[:32])
            return {"__binary__": len(b), "mime": kind[1] if kind else None, "path": v.get("path")}
        if isinstance(v, dict):
            return {str(k): conv(x) for k, x in v.items()}
        if isinstance(v, list):
            return [conv(x) for x in v]
        return jsonable(v)

    return {str(k): conv(v) for k, v in row.items()}


def _count_lines(path: Path) -> int:
    n = 0
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 22):
            n += chunk.count(b"\n")
    return n


def _rows_in(f: DataFile) -> int | None:
    from frontierlm.modules.dataset_imports.formats import count_rows

    if f.format in ("csv", "tsv", "jsonl") and f.size > BIG_FILE and not f.path.name.endswith(".gz"):
        return max(_count_lines(f.path) - (1 if f.format != "jsonl" else 0), 0)  # fast estimate
    if f.format == "json" and f.size > BIG_FILE:
        return None
    return count_rows(f)


def _sample_rows(m: Materialized) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(rows for profiling, data-file summaries) — reads at most PROFILE_ROWS rows."""
    per_file = max(PROFILE_ROWS // max(len(m.data_files), 1), 50)
    rows: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    for f in m.data_files:
        taken = 0
        for batch in iter_batches(f, min(per_file, 500)):
            for r in batch:
                rows.append({"__file__": f.name, "__split__": f.split_hint, "row": r})
                taken += 1
                if taken >= per_file:
                    break
            if taken >= per_file:
                break
        files.append(
            {
                "name": f.name,
                "format": f.format,
                "size": f.size,
                "split_hint": f.split_hint,
                "rows": _rows_in(f),
            }
        )
    return rows, files


async def inspect_import(import_id: uuid.UUID, store: ObjectStore | None = None) -> None:
    settings = get_settings()
    store = store or get_object_store()
    async with session_scope() as s:
        imp = await s.get(DatasetImport, import_id)
        if imp is None or imp.status != ImportStatus.INSPECTING:
            return
        source_type, source, files = imp.source_type, dict(imp.source), list(imp.files)
    workdir = Path(settings.import_workdir) / f"inspect-{import_id}"
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        result = await _inspect(import_id, source_type, source, files, workdir, store)
        async with session_scope() as s:
            imp = await s.get(DatasetImport, import_id)
            if imp is None or imp.status != ImportStatus.INSPECTING:
                return
            for k, v in result.items():
                setattr(imp, k, v)
            if not imp.mapping:
                imp.mapping = imp.suggestion.get("mapping", {})
            imp.status = ImportStatus.CONFIGURING
            imp.error = imp.error_code = None
        log.info("import.inspected", import_id=str(import_id))
    except (SourceError, FormatError) as exc:
        code = getattr(exc, "code", "format_error")
        await _fail(import_id, str(exc), code)
    except Exception as exc:
        log.exception("import.inspect_crashed", import_id=str(import_id))
        await _fail(import_id, f"{type(exc).__name__}: {exc}", "internal_error")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


async def _fail(import_id: uuid.UUID, message: str, code: str) -> None:
    async with session_scope() as s:
        imp = await s.get(DatasetImport, import_id)
        if imp is not None:
            imp.status = ImportStatus.FAILED
            imp.error, imp.error_code = message[:4000], code


async def _inspect(
    import_id: uuid.UUID,
    source_type: SourceType,
    source: dict[str, Any],
    files: list[dict[str, Any]],
    workdir: Path,
    store: ObjectStore,
) -> dict[str, Any]:
    settings = get_settings()
    revision: str | None = None
    if source_type == SourceType.HUGGINGFACE:
        info = await hf.describe(source["repo"])
        config = source.get("config") or (info["configs"][0]["name"] if info["configs"] else None)
        if config is None:
            raise SourceError("this dataset has no viewable configs", code="hf_no_configs")
        conf = next((c for c in info["configs"] if c["name"] == config), None)
        if conf is None:
            raise SourceError(f"config '{config}' not found", code="hf_not_found")
        splits = source.get("splits") or [s["split"] for s in conf["splits"]]
        rows: list[dict[str, Any]] = []
        data_files = []
        for split in splits:
            first, _ = await hf.first_rows(source["repo"], config, split)
            rows += [{"__file__": split, "__split__": split, "row": r} for r in first]
            n = next((s["num_rows"] for s in conf["splits"] if s["split"] == split), None)
            data_files.append(
                {
                    "name": f"{config}/{split}",
                    "format": "parquet",
                    "size": None,
                    "split_hint": split,
                    "rows": n,
                }
            )
        revision = info.get("sha")
        extra: dict[str, Any] = {
            "source": {**source, "config": config, "splits": splits, "license": info.get("license")}
        }
    elif source_type == SourceType.DATASET_VERSION:
        dv_id = uuid.UUID(source["version_id"])
        rows = []
        async for batch in version_batches(dv_id, size=500, limit=PROFILE_ROWS):
            rows += [{"__file__": "dataset", "__split__": r.split_hint, "row": r.data} for r in batch]
        async with session_scope() as s:
            dv = await s.get(DatasetVersion, dv_id)
            total = dv.num_samples if dv else None
            task = (dv.task_type if dv else None) or "multiple_choice"
            splits_count = dv.splits if dv else {}
        data_files = [
            {"name": f"split {k}", "format": "dataset", "size": None, "split_hint": k, "rows": v}
            for k, v in splits_count.items()
        ]
        keys = lambda section: sorted({k for r in rows for k in (r["row"].get(section) or {})})  # noqa: E731
        suggestion = {
            "mapping": identity_mapping(keys("input"), keys("reference"), keys("metadata"), task),
            "notes": ["Copies samples unchanged from the source version — choose a sample size below."],
        }
        schema = describe_schema([r["row"] for r in rows])
        return {
            "inspection": _summary(rows, data_files, schema, total),
            "suggestion": suggestion,
            "source_revision": source.get("checksum"),
        }
    else:
        if source_type == SourceType.URL:
            m = await materialize_url(
                source["url"],
                workdir,
                settings.import_max_file_bytes,
                settings.import_max_archive_bytes,
                settings.import_allow_private_urls,
            )
            # Keep the exact bytes we inspected: the import reads this copy, not the live URL.
            meta = m.files_meta[0]
            key = f"raw/{import_id}/url/{meta['name']}"
            local = workdir / "raw" / meta["name"]
            await store.put_file(key, str(local))
            files = [
                {
                    "file_id": "url",
                    "name": meta["name"],
                    "size": meta["size"],
                    "key": key,
                    "status": "uploaded",
                    "sha256": meta["sha256"],
                }
            ]
            extra = {"files": files}
        else:
            collection = await _maybe_collection(import_id, files, workdir, store)
            if collection is not None:
                return collection
            m = await materialize_upload(files, store, workdir, settings.import_max_archive_bytes)
            sha = {f["name"]: f["sha256"] for f in m.files_meta}
            extra = {"files": [{**f, "sha256": sha.get(f["name"])} for f in files]}
        rows, data_files = await asyncio.to_thread(_sample_rows, m)
        revision = m.revision
        if m.assets:
            extra["archive_assets"] = len(m.assets)

    schema = describe_schema([r["row"] for r in rows])
    suggestion = suggest_mapping(schema, [r["__split__"] for r in rows])
    total = (
        sum(f["rows"] for f in data_files if f["rows"])
        if all(f["rows"] is not None for f in data_files)
        else None
    )
    out: dict[str, Any] = {
        "inspection": _summary(rows, data_files, schema, total)
        | ({"archive_assets": extra.pop("archive_assets")} if "archive_assets" in extra else {}),
        "suggestion": suggestion,
        "source_revision": revision,
    }
    out.update(extra)
    return out


async def _maybe_collection(
    import_id: uuid.UUID, files: list[dict[str, Any]], workdir: Path, store: ObjectStore
) -> dict[str, Any] | None:
    """A single uploaded ZIP that contains JSONL files is imported as a collection of datasets."""
    from frontierlm.modules.dataset_imports.collection.prepare import archive_has_jsonl, inspect_collection
    from frontierlm.modules.dataset_imports.collection.zipreader import ZipFormatError
    from frontierlm.modules.dataset_imports.sources.base import sha256_file

    done = [f for f in files if f.get("status") == "uploaded"]
    if len(done) != 1 or not done[0]["name"].lower().endswith(".zip"):
        return None
    f = done[0]
    local = workdir / "archive.zip"
    try:
        await store.download_file(f["key"], str(local))
    except Exception as exc:
        raise SourceError(f"could not read uploaded file {f['name']}: {exc}", retryable=True) from exc
    try:
        if not await asyncio.to_thread(archive_has_jsonl, local):
            return None
    except ZipFormatError as exc:
        raise FormatError(f"{f['name']}: {exc}") from exc
    sha = await asyncio.to_thread(sha256_file, local)
    archive = {**f, "sha256": sha, "size": local.stat().st_size}
    from frontierlm.modules.dataset_imports.service import default_name

    out = await inspect_collection(
        import_id,
        archive,
        default_name(f["name"]),
        local,
        workdir / "c",
        store,
        get_settings().import_max_archive_bytes,
    )
    out["files"] = [{**x, "sha256": sha} if x["file_id"] == f["file_id"] else x for x in files]
    return out


async def recheck_collection(import_id: uuid.UUID, store: ObjectStore | None = None) -> None:
    """Worker job: re-run the reference check after the user edited the collection plan."""
    from frontierlm.modules.dataset_imports.collection.config import CollectionConfig
    from frontierlm.modules.dataset_imports.collection.prepare import recheck

    settings = get_settings()
    store = store or get_object_store()
    async with session_scope() as s:
        imp = await s.get(DatasetImport, import_id)
        if imp is None or imp.status != ImportStatus.INSPECTING or imp.inspection.get("mode") != "collection":
            return
        inspection, config = dict(imp.inspection), CollectionConfig.model_validate(imp.collection)
    workdir = Path(settings.import_workdir) / f"recheck-{import_id}"
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        updated = await recheck(import_id, inspection, config, workdir, store)
        async with session_scope() as s:
            imp = await s.get(DatasetImport, import_id)
            if imp is None or imp.status != ImportStatus.INSPECTING:
                return
            imp.inspection = updated
            cfg = dict(imp.collection)
            for d in cfg["datasets"]:  # new datasets get the suggested mapping
                if not d.get("mapping"):
                    d["mapping"] = updated["datasets"].get(d["key"], {}).get("suggested_mapping")
            imp.collection = cfg
            imp.status = ImportStatus.CONFIGURING
            imp.progress = {}
        log.info("import.rechecked", import_id=str(import_id))
    except Exception as exc:
        log.exception("import.recheck_crashed", import_id=str(import_id))
        await _fail(import_id, f"{type(exc).__name__}: {exc}", "internal_error")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _summary(
    rows: list[dict[str, Any]],
    data_files: list[dict[str, Any]],
    schema: list[dict[str, Any]],
    total: int | None,
) -> dict[str, Any]:
    split_hints = Counter(r["__split__"] for r in rows if r["__split__"])
    return {
        "data_files": data_files,
        "schema": schema,
        "total_rows": total,
        "profiled_rows": len(rows),
        "split_hints": dict(split_hints),
        "preview_rows": [
            {"file": r["__file__"], "split_hint": r["__split__"], "row": preview_safe(r["row"])}
            for r in rows[:: max(1, len(rows) // PREVIEW_ROWS)][:PREVIEW_ROWS]  # spread across files
        ],
    }
