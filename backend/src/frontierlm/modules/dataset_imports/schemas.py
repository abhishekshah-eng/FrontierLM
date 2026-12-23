from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl

from frontierlm.core.schemas import ORMModel


class UploadSourceIn(BaseModel):
    type: Literal["upload"] = "upload"
    name: str | None = Field(None, max_length=300)


class UrlSourceIn(BaseModel):
    type: Literal["url"]
    url: HttpUrl
    name: str | None = Field(None, max_length=300)


class HuggingFaceSourceIn(BaseModel):
    type: Literal["huggingface"]
    repo: str = Field(..., pattern=r"^[A-Za-z0-9][\w.-]*(/[\w.-]+)?$", max_length=200)
    config: str | None = None
    splits: list[str] | None = None
    name: str | None = Field(None, max_length=300)


class DatasetVersionSourceIn(BaseModel):
    type: Literal["dataset_version"]
    dataset_slug: str
    version: int
    name: str | None = Field(None, max_length=300)


class ImportCreate(BaseModel):
    source: UploadSourceIn | UrlSourceIn | HuggingFaceSourceIn | DatasetVersionSourceIn = Field(
        ..., discriminator="type"
    )
    target: dict[str, Any] | None = Field(
        None, description="Destination, e.g. {'existing_slug': 'my-dataset'} to add a new version"
    )


class FileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=500)
    size: int = Field(..., ge=1)
    content_type: str | None = None


class FileOut(BaseModel):
    file_id: str
    name: str
    size: int
    status: str
    part_size: int
    parts_total: int


class ImportConfigIn(BaseModel):
    """Recipe + options. Each part is validated with the domain models (mapping, sampling…)."""

    mapping: dict[str, Any] | None = None
    sampling: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    target: dict[str, Any] | None = None
    collection: dict[str, Any] | None = None  # ZIP collection plan


class ImportOut(ORMModel):
    id: uuid.UUID
    name: str
    status: str
    source_type: str
    source: dict[str, Any]
    files: list[Any]
    source_revision: str | None
    inspection: dict[str, Any]
    suggestion: dict[str, Any]
    mapping: dict[str, Any]
    sampling: dict[str, Any]
    validation: dict[str, Any]
    target: dict[str, Any]
    progress: dict[str, Any]
    report: dict[str, Any]
    error: str | None
    error_code: str | None
    attempts: int
    cancel_requested: bool
    dataset_id: uuid.UUID | None
    dataset_version_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    dataset_slug: str | None = None
    dataset_version: int | None = None
    collection: dict[str, Any] = {}
    checkpoint: dict[str, Any] = {}
    collection_id: uuid.UUID | None = None
    collection_slug: str | None = None


class ImportSummary(ORMModel):
    id: uuid.UUID
    name: str
    status: str
    source_type: str
    progress: dict[str, Any]
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    dataset_version_id: uuid.UUID | None
    dataset_slug: str | None = None
    dataset_version: int | None = None
    total_rows: int | None = None
    rows_written: int | None = None


class PreviewSample(BaseModel):
    file: str
    row: int
    valid: bool
    issues: list[dict[str, Any]]
    sample: dict[str, Any] | None


class PreviewOut(BaseModel):
    rows: int
    valid: int
    invalid: int
    issues: list[dict[str, Any]]
    samples: list[PreviewSample]
    splits: dict[str, int]
    mapping_errors: list[str] = []


class SamplingEstimate(BaseModel):
    population: int | None
    selected: int | None
    seed: int | None


class DeriveIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    sampling: dict[str, Any]
