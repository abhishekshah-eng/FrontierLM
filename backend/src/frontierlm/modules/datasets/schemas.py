from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from frontierlm.core.schemas import ORMModel
from frontierlm.modules.datasets.models import DatasetVersionStatus


class DatasetVersionOut(ORMModel):
    id: uuid.UUID
    version: int
    status: DatasetVersionStatus
    source_revision: str | None
    checksum: str | None
    storage_uri: str | None
    num_samples: int
    splits: dict[str, Any]
    subsets: dict[str, Any]
    error: str | None
    created_at: datetime


class DatasetOut(ORMModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str
    task_type: str
    modality: str
    category: str
    source: dict[str, Any]
    loader: str
    created_at: datetime
    versions: list[DatasetVersionOut] = []


class DatasetImportRequest(BaseModel):
    loader: str = Field(..., examples=["mmlu"])
    options: dict[str, Any] = Field(
        default_factory=dict,
        description="Loader options, e.g. {'revision': '<git sha>', 'splits': ['test','dev']}",
    )


class DatasetSampleOut(ORMModel):
    id: uuid.UUID
    split: str
    ordinal: int
    external_id: str
    subset: str | None
    category: str | None
    input: dict[str, Any]
    reference: dict[str, Any]
    metadata: dict[str, Any] = Field(validation_alias="metadata_")


class LoaderOut(BaseModel):
    slug: str
    name: str
    description: str
    task_type: str
    modality: str
    category: str
    source: dict[str, Any]
    default_eval_split: str
    default_fewshot_split: str | None
    default_evaluator: str
