"""Rows of a Hugging Face dataset, read from its Parquet export (one small download per subset)."""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from typing import Any, ClassVar

import pyarrow.parquet as pq  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field

from frontierlm.core.errors import ValidationError
from frontierlm.modules.external_scores.connectors.base import (
    Columns,
    Connector,
    ConnectorSettings,
    FetchContext,
    Record,
    download,
    first,
    get_with_retry,
    raise_for_status,
    split_source,
    to_date,
    to_float,
)

MAX_ROWS = 200_000


class Subset(BaseModel):
    """One benchmark = one (config, split), optionally narrowed to rows with given values."""

    model_config = ConfigDict(extra="forbid")

    config: str
    split: str = "train"
    filter: dict[str, str] = Field(default_factory=dict, description="Keep rows where column == value")
    benchmark: str
    benchmark_name: str | None = None
    setting: str = ""
    unit: str | None = None
    source_url: str | None = None


class HuggingFaceSettings(ConnectorSettings):
    dataset: str = Field(pattern=r"^[\w.\-]+/[\w.\-]+$")
    api: str = "https://datasets-server.huggingface.co"
    columns: Columns
    subsets: list[Subset] = Field(min_length=1)


class HuggingFaceRowsConnector(Connector):
    name: ClassVar[str] = "huggingface_rows"
    Settings: ClassVar[type[ConnectorSettings]] = HuggingFaceSettings

    async def fetch(self, settings: HuggingFaceSettings, ctx: FetchContext) -> AsyncIterator[Record]:
        auth = {"authorization": f"Bearer {ctx.api_key}"} if ctx.api_key else {}
        r = await get_with_retry(
            ctx, f"{settings.api.rstrip('/')}/parquet", params={"dataset": settings.dataset}, headers=auth
        )
        raise_for_status(r, f"{settings.dataset} parquet listing")
        files: dict[tuple[str, str], list[str]] = {}
        for f in r.json().get("parquet_files", []):
            files.setdefault((f["config"], f["split"]), []).append(f["url"])

        for sub in settings.subsets:
            urls = files.get((sub.config, sub.split))
            if not urls:
                raise ValidationError(f"{settings.dataset} has no subset {sub.config}/{sub.split}")
            rows: list[dict[str, Any]] = []
            for url in urls:
                table = pq.read_table(io.BytesIO(await download(ctx, url, auth)))
                rows.extend(table.to_pylist())
                if len(rows) > MAX_ROWS:
                    raise ValidationError(f"{sub.config}/{sub.split} has more than {MAX_ROWS:,} rows")
            for row in rows:
                if any(str(row.get(k)) != v for k, v in sub.filter.items()):
                    continue
                rec = _record(row, settings.columns, sub)
                if rec:
                    yield rec


def _record(row: dict[str, Any], cols: Columns, sub: Subset) -> Record | None:
    key = first(row, cols.model_key)
    value = to_float(first(row, cols.score))
    if not key or value is None:
        return None
    url, label = split_source(first(row, cols.source_url), first(row, cols.source_label))
    lab = first(row, cols.lab)
    return Record(
        model_key=str(key),
        model_name=str(first(row, cols.model_name) or key),
        lab=str(lab) if lab else None,
        benchmark_key=sub.benchmark,
        benchmark_name=sub.benchmark_name,
        value=value,
        unit=sub.unit,
        stderr=to_float(first(row, cols.stderr)),
        setting=sub.setting or str(first(row, cols.setting) or ""),
        source_url=sub.source_url or url,
        source_label=label,
        notes=str(first(row, cols.notes) or ""),
        as_of=to_date(first(row, cols.as_of)),
        raw={"config": sub.config, "split": sub.split, **{k: v for k, v in row.items() if v is not None}},
    )
