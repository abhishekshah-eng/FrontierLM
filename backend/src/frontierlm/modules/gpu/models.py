"""GPU machines reached over SSH, and their machine checks."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from frontierlm.db.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, str_enum


class MachineStatus(StrEnum):
    NEW = "new"
    CHECKING = "checking"
    READY = "ready"
    WARNING = "warning"
    UNUSABLE = "unusable"
    UNREACHABLE = "unreachable"


class CheckStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class GpuMachine(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "gpu_machines"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    username: Mapped[str] = mapped_column(String(100))
    auth_method: Mapped[str] = mapped_column(String(16))
    credential_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("credentials.id", ondelete="SET NULL"))
    key_fingerprint: Mapped[str | None] = mapped_column(String(100))
    host_key: Mapped[str] = mapped_column(Text)
    host_key_fingerprint: Mapped[str] = mapped_column(String(100))
    workspace: Mapped[str] = mapped_column(String(500))
    status: Mapped[MachineStatus] = mapped_column(str_enum(MachineStatus), default=MachineStatus.NEW)
    facts: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(200))

    checks: Mapped[list[MachineCheckRun]] = relationship(
        back_populates="machine", cascade="all, delete-orphan", order_by="MachineCheckRun.created_at.desc()"
    )


class MachineCheckRun(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "gpu_machine_checks"

    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gpu_machines.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[CheckStatus] = mapped_column(str_enum(CheckStatus), default=CheckStatus.QUEUED)
    result: Mapped[str | None] = mapped_column(String(16))
    steps: Mapped[list[Any]] = mapped_column(default=list, server_default="[]")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    machine: Mapped[GpuMachine] = relationship(back_populates="checks")


class InstallStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    REMOVED = "removed"


class VllmInstall(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "gpu_installs"

    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gpu_machines.id", ondelete="CASCADE"), index=True
    )
    method: Mapped[str] = mapped_column(String(16))
    accelerator: Mapped[str] = mapped_column(String(50))
    version: Mapped[str] = mapped_column(String(200))
    target: Mapped[str] = mapped_column(String(500))  # image:tag, or the environment's folder
    status: Mapped[InstallStatus] = mapped_column(str_enum(InstallStatus), default=InstallStatus.QUEUED)
    log: Mapped[str] = mapped_column(Text, default="", server_default="")
    error: Mapped[str | None] = mapped_column(Text)
    pgid: Mapped[int | None] = mapped_column(Integer)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(200))


class ModelFileStatus(StrEnum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    VERIFYING = "verifying"
    READY = "ready"
    FAILED = "failed"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    REMOVED = "removed"


class MachineModel(UUIDPrimaryKey, CreatedAt, Base):
    """Weights on a machine: downloaded from Hugging Face, or a folder that was already there."""

    __tablename__ = "gpu_models"

    machine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gpu_machines.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(16))  # huggingface | path
    repo_id: Mapped[str | None] = mapped_column(String(200))
    revision: Mapped[str | None] = mapped_column(String(100))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    path: Mapped[str] = mapped_column(String(1000))
    status: Mapped[ModelFileStatus] = mapped_column(str_enum(ModelFileStatus), default=ModelFileStatus.QUEUED)
    total_bytes: Mapped[int | None] = mapped_column(BigInteger)
    done_bytes: Mapped[int | None] = mapped_column(BigInteger)
    files: Mapped[list[Any]] = mapped_column(default=list, server_default="[]")
    config: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    info: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    log: Mapped[str] = mapped_column(Text, default="", server_default="")
    error: Mapped[str | None] = mapped_column(Text)
    pgid: Mapped[int | None] = mapped_column(Integer)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(200))
