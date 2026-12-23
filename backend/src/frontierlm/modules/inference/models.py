from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from frontierlm.db.base import Base, CreatedAt, UUIDPrimaryKey, str_enum


class JobStatus(StrEnum):
    PENDING = "pending"  # created, not yet published to the queue
    QUEUED = "queued"  # published to Redis
    RUNNING = "running"  # claimed by a worker (lease held)
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


OPEN_JOB_STATUSES = (JobStatus.PENDING, JobStatus.QUEUED, JobStatus.RUNNING)
TERMINAL_JOB_STATUSES = (JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED)


class InferenceJob(UUIDPrimaryKey, CreatedAt, Base):
    """One unit of work: sample × run × generation index. ``job_key`` makes creation idempotent."""

    __tablename__ = "inference_jobs"
    __table_args__ = (Index("ix_inference_jobs_run_status", "run_id", "status"),)

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    sample_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_samples.id"))
    generation_index: Mapped[int] = mapped_column(Integer, default=0)
    job_key: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[JobStatus] = mapped_column(str_enum(JobStatus), default=JobStatus.PENDING)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    trace_id: Mapped[str] = mapped_column(String(32))
    worker_id: Mapped[str | None] = mapped_column(String(100))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(Text)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InferenceResult(UUIDPrimaryKey, CreatedAt, Base):
    """The stored model output — independent of evaluation, so it can be re-scored any time."""

    __tablename__ = "inference_results"

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inference_jobs.id", ondelete="CASCADE"), unique=True
    )
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    sample_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_samples.id"))
    generation_index: Mapped[int] = mapped_column(Integer, default=0)
    request: Mapped[dict[str, Any]] = mapped_column()  # rendered messages + params
    output_text: Mapped[str] = mapped_column(Text)
    finish_reason: Mapped[str] = mapped_column(String(30))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 8))
    provider_request_id: Mapped[str | None] = mapped_column(String(200))
    model_version: Mapped[str | None] = mapped_column(String(200))
    raw_response: Mapped[dict[str, Any] | None] = mapped_column()


class InferenceAttempt(UUIDPrimaryKey, CreatedAt, Base):
    """Every failed provider call, for failure analysis (error codes, rates, latency)."""

    __tablename__ = "inference_attempts"
    __table_args__ = (Index("ix_inference_attempts_run_code", "run_id", "error_code"),)

    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inference_jobs.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    attempt: Mapped[int] = mapped_column(Integer)
    error_code: Mapped[str] = mapped_column(String(50))
    error_message: Mapped[str] = mapped_column(Text)
    status_code: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    trace_id: Mapped[str] = mapped_column(String(32))
