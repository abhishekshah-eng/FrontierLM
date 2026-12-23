"""Resolve asset references found in records, validate them, and store them content-addressed."""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from frontierlm.db.session import session_scope
from frontierlm.infra.storage import ObjectStore
from frontierlm.modules.dataset_imports.assets import kind_from_name, sniff
from frontierlm.modules.dataset_imports.models import DatasetAsset
from frontierlm.modules.dataset_imports.normalizer import Issue, IssueCode

EXT_FOR_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/tiff": ".tif",
    "application/pdf": ".pdf",
    "audio/wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/flac": ".flac",
    "audio/ogg": ".ogg",
    "audio/mp4": ".m4a",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
}


@dataclass(slots=True)
class ResolvedAsset:
    kind: str
    mime: str
    name: str | None
    data: bytes | None = None
    path: Path | None = None
    url: str | None = None  # hosted elsewhere — referenced, not copied
    existing: dict[str, Any] | None = None  # already stored (derived datasets)


class AssetResolver:
    def __init__(self, archive_assets: dict[str, Path], max_bytes: int) -> None:
        self.archive = archive_assets
        self.max_bytes = max_bytes

    def resolve(self, ref: dict[str, Any]) -> tuple[ResolvedAsset | None, Issue | None]:
        value, wanted, mode = ref["value"], ref.get("kind", "auto"), ref.get("resolve", "auto")
        field = f"assets[{ref['path']}]"
        if isinstance(value, dict) and value.get("asset_id"):
            return ResolvedAsset(
                kind=value.get("kind", "image"),
                mime=value.get("mime", ""),
                name=value.get("name"),
                existing=value,
            ), None
        if isinstance(value, dict) and "b64" in value and mode in ("auto", "bytes"):
            data = base64.b64decode(value["b64"])
            return self._check(
                ResolvedAsset(kind="", mime="", name=value.get("path"), data=data), data[:32], wanted, field
            )
        if isinstance(value, dict) and isinstance(value.get("src"), str):
            value = value["src"]
        if isinstance(value, str):
            v = value.strip()
            if v.startswith(("http://", "https://")) and mode in ("auto", "url"):
                guess = kind_from_name(v)
                if guess is None:
                    return None, Issue(
                        IssueCode.UNSUPPORTED_ASSET, f"can't tell the media type of {v[:80]}", field
                    )
                return ResolvedAsset(
                    kind=guess[0], mime=guess[1], name=PurePosixPath(v.split("?")[0]).name, url=v
                ), None
            if mode in ("auto", "archive_path"):
                rel = v.lstrip("./")
                path = self.archive.get(rel) or self.archive.get(PurePosixPath(rel).name)
                if path is None:
                    return None, Issue(
                        IssueCode.MISSING_ASSET, f"file '{v[:120]}' not found in the upload", field
                    )
                size = path.stat().st_size
                if size > self.max_bytes:
                    return None, Issue(
                        IssueCode.ASSET_TOO_LARGE,
                        f"{v} is {size / 1e6:.0f} MB (limit {self.max_bytes / 1e6:.0f} MB)",
                        field,
                    )
                with path.open("rb") as fh:
                    head = fh.read(32)
                return self._check(ResolvedAsset(kind="", mime="", name=rel, path=path), head, wanted, field)
        return None, Issue(IssueCode.MISSING_ASSET, "asset value is not a file, bytes or URL", field)

    def _check(
        self, asset: ResolvedAsset, head: bytes, wanted: str, field: str
    ) -> tuple[ResolvedAsset | None, Issue | None]:
        if asset.data is not None and len(asset.data) > self.max_bytes:
            return None, Issue(IssueCode.ASSET_TOO_LARGE, f"asset is {len(asset.data) / 1e6:.0f} MB", field)
        detected = sniff(head) or (kind_from_name(asset.name) if asset.name else None)
        if detected is None:
            return None, Issue(
                IssueCode.UNSUPPORTED_ASSET, f"unsupported media type ({asset.name or 'bytes'})", field
            )
        if wanted != "auto" and detected[0] != wanted:
            return None, Issue(IssueCode.UNSUPPORTED_ASSET, f"expected {wanted}, got {detected[0]}", field)
        asset.kind, asset.mime = detected
        return asset, None


class AssetWriter:
    """Uploads each distinct file once (key = sha256) and records it in dataset_assets."""

    def __init__(self, store: ObjectStore) -> None:
        self.store = store
        self._cache: dict[str, dict[str, Any]] = {}
        self.bytes_written = 0

    async def store_asset(self, asset: ResolvedAsset, role: str) -> dict[str, Any]:
        if asset.existing is not None:
            return {**asset.existing, "role": role}
        if asset.url is not None:
            return {
                "asset_id": None,
                "kind": asset.kind,
                "mime": asset.mime,
                "url": asset.url,
                "role": role,
                "name": asset.name,
            }
        data = asset.data if asset.data is not None else asset.path.read_bytes()  # type: ignore[union-attr]
        sha = hashlib.sha256(data).hexdigest()
        if sha not in self._cache:
            self._cache[sha] = await self._persist(sha, data, asset)
        return {**self._cache[sha], "role": role, "name": asset.name}

    async def _persist(self, sha: str, data: bytes, asset: ResolvedAsset) -> dict[str, Any]:
        key = f"assets/{sha[:2]}/{sha}{EXT_FOR_MIME.get(asset.mime, '')}"
        async with session_scope() as session:
            row = await session.scalar(select(DatasetAsset).where(DatasetAsset.sha256 == sha))
            if row is None:
                if not await self.store.exists(key):
                    await self.store.put_bytes(key, data, content_type=asset.mime)
                    self.bytes_written += len(data)
                await session.execute(
                    insert(DatasetAsset)
                    .values(
                        sha256=sha,
                        kind=asset.kind,
                        mime=asset.mime,
                        size=len(data),
                        storage_key=key,
                        original_name=asset.name,
                    )
                    .on_conflict_do_nothing(index_elements=["sha256"])
                )
                row = await session.scalar(select(DatasetAsset).where(DatasetAsset.sha256 == sha))
            assert row is not None
            return {
                "asset_id": str(row.id),
                "sha256": sha,
                "kind": row.kind,
                "mime": row.mime,
                "size": row.size,
            }
