from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from frontierlm.db.base import Base, CreatedAt, UUIDPrimaryKey, str_enum


class EvaluationStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ScoreOutcome(StrEnum):
    CORRECT = "correct"
    INCORRECT = "incorrect"
    INVALID = "invalid"  # model answered, but no parsable answer
    INFERENCE_FAILED = "inference_failed"  # no model output at all


class EvaluationRun(UUIDPrimaryKey, CreatedAt, Base):
    """Scoring of one run's stored outputs by one evaluator version. Re-runnable."""

    __tablename__ = "evaluation_runs"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    evaluator: Mapped[str] = mapped_column(String(100))
    evaluator_version: Mapped[str] = mapped_column(String(20))
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    status: Mapped[EvaluationStatus] = mapped_column(
        str_enum(EvaluationStatus), default=EvaluationStatus.PENDING
    )
    metrics: Mapped[dict[str, Any]] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SampleScore(UUIDPrimaryKey, Base):
    __tablename__ = "sample_scores"
    __table_args__ = (
        UniqueConstraint("evaluation_run_id", "job_id"),
        Index("ix_sample_scores_eval_outcome", "evaluation_run_id", "outcome"),
    )

    evaluation_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inference_jobs.id", ondelete="CASCADE"))
    result_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("inference_results.id", ondelete="CASCADE")
    )
    sample_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_samples.id"))
    subset: Mapped[str | None] = mapped_column(String(100))
    category: Mapped[str | None] = mapped_column(String(100))
    outcome: Mapped[ScoreOutcome] = mapped_column(str_enum(ScoreOutcome))
    score: Mapped[float] = mapped_column(Float)
    is_correct: Mapped[bool] = mapped_column(Boolean)
    extracted_answer: Mapped[str | None] = mapped_column(String(200))
    expected_answer: Mapped[str | None] = mapped_column(String(200))
    details: Mapped[dict[str, Any]] = mapped_column(default=dict)
