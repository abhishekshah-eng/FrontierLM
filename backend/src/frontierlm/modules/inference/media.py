"""Input media for an inference request: a record's stored images, loaded from object storage."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import ValidationError
from frontierlm.infra.storage import get_object_store
from frontierlm.modules.dataset_imports.models import DatasetAsset
from frontierlm.modules.inference.types import ImageInput

# Gemini rejects requests whose inline data passes ~20 MB; stop well before that with a clear message.
MAX_INLINE_BYTES = 18 * 1024 * 1024


def input_image_refs(assets: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The record's images that are model input (not reference/answer media)."""
    return [
        a
        for a in assets or []
        if a.get("role", "input") == "input"
        and (a.get("kind") == "image" or str(a.get("mime", "")).startswith("image/"))
    ]


async def load_input_images(session: AsyncSession, assets: list[dict[str, Any]] | None) -> list[ImageInput]:
    refs = input_image_refs(assets)
    if not refs:
        return []
    ids = [uuid.UUID(a["asset_id"]) for a in refs if a.get("asset_id")]
    shas = [a["sha256"] for a in refs if a.get("sha256") and not a.get("asset_id")]
    rows = (
        await session.scalars(
            select(DatasetAsset).where(DatasetAsset.id.in_(ids) | DatasetAsset.sha256.in_(shas))
        )
    ).all()
    by_id = {str(r.id): r for r in rows}
    by_sha = {r.sha256: r for r in rows}
    store = get_object_store()
    images: list[ImageInput] = []
    total = 0
    for ref in refs:
        row = by_id.get(str(ref.get("asset_id"))) or by_sha.get(ref.get("sha256", ""))
        if row is None:
            raise ValidationError(f"input image {ref.get('sha256', '?')[:12]}… is not in storage")
        data = await store.get_bytes(row.storage_key)
        total += len(data)
        if total > MAX_INLINE_BYTES:
            raise ValidationError(
                f"input images exceed {MAX_INLINE_BYTES // (1024 * 1024)} MB for one request"
            )
        images.append(ImageInput(mime=row.mime, data=data, sha256=row.sha256, asset_id=str(row.id)))
    return images
