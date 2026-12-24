from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, computed_field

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
    task_type: str | None = None
    import_id: uuid.UUID | None = None
    parent_version_id: uuid.UUID | None = None
    import_options: dict[str, Any] = {}  # provenance: source, revision, mapping, sampling, seed…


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
    collection_id: uuid.UUID | None = None
    collection_path: str | None = None
    parent_id: uuid.UUID | None = None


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
    task_type: str | None = None
    assets: list[Any] = []
    source_file: str | None = None
    source_line: int | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sample_id(self) -> uuid.UUID:
        return self.id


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
