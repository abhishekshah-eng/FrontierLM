from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from frontierlm.db.base import Base, Timestamps, UUIDPrimaryKey, str_enum


class ExperimentStatus(StrEnum):
    DRAFT = "draft"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    PENDING = "pending"  # waiting for the planner to create jobs
    RUNNING = "running"  # inference in progress
    PAUSED = "paused"  # manually, or automatically after a run-fatal error
    EVALUATING = "evaluating"  # all jobs terminal, scoring in progress
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_RUN_STATUSES = (RunStatus.PENDING, RunStatus.RUNNING, RunStatus.EVALUATING)
TERMINAL_RUN_STATUSES = (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED)


class Experiment(UUIDPrimaryKey, Timestamps, Base):
    """A benchmark experiment: one dataset version × one prompt version × N model targets.

    ``manifest`` freezes every input (dataset checksum, prompt text, params, protocol) at creation,
    so results stay reproducible even if registry entries change later.
    """

    __tablename__ = "experiments"

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[ExperimentStatus] = mapped_column(
        str_enum(ExperimentStatus), default=ExperimentStatus.DRAFT
    )
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_versions.id"))
    prompt_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prompt_versions.id"))
    protocol: Mapped[dict[str, Any]] = mapped_column()
    manifest: Mapped[dict[str, Any]] = mapped_column()
    manifest_checksum: Mapped[str] = mapped_column(String(64))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    runs: Mapped[list[Run]] = relationship(back_populates="experiment", order_by="Run.created_at")


class Run(UUIDPrimaryKey, Timestamps, Base):
    """One model target inside an experiment (model deployment + inference config)."""

    __tablename__ = "runs"

    experiment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experiments.id", ondelete="CASCADE"))
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("models.id"))
    deployment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("deployments.id"))
    inference_config_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inference_configs.id"))
    status: Mapped[RunStatus] = mapped_column(str_enum(RunStatus), default=RunStatus.PENDING, index=True)
    total_jobs: Mapped[int] = mapped_column(Integer, default=0)
    paused_reason: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    inference_finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    experiment: Mapped[Experiment] = relationship(back_populates="runs")
    model: Mapped["Model"] = relationship()  # type: ignore[name-defined]  # noqa: F821, UP037
    deployment: Mapped["Deployment"] = relationship()  # type: ignore[name-defined]  # noqa: F821, UP037
    inference_config: Mapped["InferenceConfig"] = relationship()  # type: ignore[name-defined]  # noqa: F821, UP037
