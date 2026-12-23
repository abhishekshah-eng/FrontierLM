"""An existing dataset version as a source — used to derive smaller (sampled) datasets."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select, tuple_

from frontierlm.db.session import session_scope
from frontierlm.modules.dataset_imports.normalizer import RawRecord
from frontierlm.modules.datasets.models import DatasetSample


def sample_to_raw(s: DatasetSample) -> dict[str, Any]:
    return {
        "external_id": s.external_id,
        "split": s.split,
        "subset": s.subset,
        "category": s.category,
        "input": s.input,
        "reference": s.reference,
        "metadata": s.metadata_,
        "assets": s.assets or [],
    }


async def version_batches(
    version_id: uuid.UUID, size: int = 2000, limit: int | None = None
) -> AsyncIterator[list[RawRecord]]:
    """Keyset-paginated stream of a version's samples in canonical order."""
    last: tuple[str, int] | None = None
    seen = 0
    while True:
        async with session_scope() as session:
            stmt = select(DatasetSample).where(DatasetSample.dataset_version_id == version_id)
            if last is not None:
                stmt = stmt.where(tuple_(DatasetSample.split, DatasetSample.ordinal) > tuple_(*last))
            stmt = stmt.order_by(DatasetSample.split, DatasetSample.ordinal).limit(size)
            rows = (await session.scalars(stmt)).all()
        if not rows:
            return
        last = (rows[-1].split, rows[-1].ordinal)
        out = [
            RawRecord(data=sample_to_raw(s), file="dataset", row=s.ordinal + 1, split_hint=s.split)
            for s in rows
        ]
        if limit is not None:
            out = out[: max(limit - seen, 0)]
        seen += len(out)
        yield out
        if limit is not None and seen >= limit:
            return


_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def identity_mapping(
    input_keys: list[str], reference_keys: list[str], metadata_keys: list[str], task_type: str
) -> dict[str, Any]:
    """Recipe that copies canonical samples unchanged (assets carried over by reference)."""

    def f(target: str, path: str) -> dict[str, Any]:
        return {"target": target, "source": {"kind": "path", "path": path}, "transforms": [], "default": None}

    fields = [f(t, t) for t in ("external_id", "split", "subset", "category")]
    fields += [f(f"input.{k}", f"input.{k}") for k in input_keys]
    fields += [f(f"reference.{k}", f"reference.{k}") for k in reference_keys]
    fields += [f(f"metadata.{k}", f"metadata.{k}") for k in metadata_keys if _KEY.match(k)]
    return {
        "task_type": task_type,
        "fields": fields,
        "assets": [{"path": "assets", "kind": "auto", "role": "input", "resolve": "auto"}],
        "unmapped": "drop",
        "default_split": "test",
    }
