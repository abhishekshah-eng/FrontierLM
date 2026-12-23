from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from frontierlm.core.schemas import ORMModel
from frontierlm.modules.evaluation.models import EvaluationStatus


class EvaluatorOut(BaseModel):
    name: str
    version: str
    description: str
    task_types: list[str]


class EvaluationRequest(BaseModel):
    evaluator: str | None = Field(None, description="Defaults to the experiment's evaluator")
    config: dict[str, Any] = Field(default_factory=dict)


class EvaluationRunOut(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    evaluator: str
    evaluator_version: str
    config: dict[str, Any]
    status: EvaluationStatus
    metrics: dict[str, Any]
    error: str | None
    created_at: datetime
    finished_at: datetime | None
