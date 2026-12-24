from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator

from frontierlm.core.schemas import ORMModel
from frontierlm.modules.experiments.models import ExperimentStatus, RunStatus


class BenchmarkProtocol(BaseModel):
    """How the benchmark is administered — part of the frozen manifest."""

    split: str = "test"
    splits: list[str] | None = Field(
        None,
        min_length=1,
        max_length=500,
        description="Evaluate several splits at once (collection imports: one per JSONL file); "
        "``split`` is then the first of them",
    )
    num_shots: int = Field(0, ge=0, le=25)
    fewshot_split: str | None = "dev"
    generations_per_sample: int = Field(1, ge=1, le=32)
    subsets: list[str] | None = Field(None, description="Restrict to these subsets (e.g. MMLU subjects)")
    max_samples_per_subset: int | None = Field(None, ge=1)
    max_samples: int | None = Field(None, ge=1)
    sample_seed: int = 0
    evaluator: str = "mcq_letter"
    max_attempts: int = Field(6, ge=1, le=20)

    model_config = {"extra": "forbid"}

    @model_validator(mode="after")
    def _splits(self) -> BenchmarkProtocol:
        if self.splits:
            self.splits = list(dict.fromkeys(self.splits))
            if self.split not in self.splits:
                self.split = self.splits[0]
        return self

    def eval_splits(self) -> list[str]:
        return self.splits or [self.split]


class RunTarget(BaseModel):
    deployment_id: uuid.UUID
    inference_config_id: uuid.UUID


class ExperimentCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    dataset_slug: str
    dataset_version: int | None = Field(None, description="Defaults to the latest ready version")
    prompt_version_id: uuid.UUID
    protocol: BenchmarkProtocol = Field(default_factory=BenchmarkProtocol)
    targets: list[RunTarget] = Field(..., min_length=1, max_length=50)
    start: bool = Field(True, description="Start immediately after creation")

    @model_validator(mode="after")
    def _unique_targets(self) -> ExperimentCreate:
        keys = {(t.deployment_id, t.inference_config_id) for t in self.targets}
        if len(keys) != len(self.targets):
            raise ValueError("Duplicate run targets")
        return self


class ModelBrief(ORMModel):
    id: uuid.UUID
    slug: str
    display_name: str
    provider: str


class RunOut(ORMModel):
    id: uuid.UUID
    experiment_id: uuid.UUID
    status: RunStatus
    total_jobs: int
    paused_reason: str | None
    error: str | None
    model: ModelBrief
    deployment_id: uuid.UUID
    inference_config_id: uuid.UUID
    created_at: datetime
    started_at: datetime | None
    inference_finished_at: datetime | None
    finished_at: datetime | None


class ExperimentOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    status: ExperimentStatus
    dataset_version_id: uuid.UUID
    prompt_version_id: uuid.UUID
    protocol: dict[str, Any]
    manifest: dict[str, Any]
    manifest_checksum: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    runs: list[RunOut] = []


class ExperimentSummary(ORMModel):
    id: uuid.UUID
    name: str
    status: ExperimentStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    dataset: str
    num_runs: int
    models: list[str]


class RunProgress(BaseModel):
    run_id: uuid.UUID
    status: RunStatus
    total: int
    by_status: dict[str, int]
    completed: int
    failed: int
    errors_by_code: dict[str, int]
    failed_attempts_by_code: dict[str, int]
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cost_usd: float
    avg_latency_ms: float | None
    p95_latency_ms: float | None
    paused_reason: str | None


class ExperimentProgress(BaseModel):
    experiment_id: uuid.UUID
    status: ExperimentStatus
    runs: list[RunProgress]
