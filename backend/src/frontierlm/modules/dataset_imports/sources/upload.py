"""Files uploaded through the API (stored under raw/<import_id>/ in object storage)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from frontierlm.infra.storage import ObjectStore
from frontierlm.modules.dataset_imports.sources.base import Materialized, SourceError, sha256_file


async def materialize_upload(
    files: list[dict[str, Any]], store: ObjectStore, workdir: Path, max_archive_bytes: int
) -> Materialized:
    done = [f for f in files if f.get("status") == "uploaded"]
    if not done:
        raise SourceError("no uploaded files", code="no_files")
    local: list[tuple[Path, str]] = []
    meta: list[dict[str, Any]] = []
    for f in done:
        target = workdir / "raw" / f["file_id"] / Path(f["name"]).name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            await store.download_file(f["key"], str(target))
        except Exception as exc:
            raise SourceError(f"could not read uploaded file {f['name']}: {exc}", retryable=True) from exc
        local.append((target, f["name"]))
        meta.append(
            {"name": f["name"], "size": target.stat().st_size, "sha256": sha256_file(target), "key": f["key"]}
        )
    revision = "sha256:" + ",".join(m["sha256"][:16] for m in meta)
    return Materialized.from_local(local, workdir, max_archive_bytes, revision=revision, files_meta=meta)
