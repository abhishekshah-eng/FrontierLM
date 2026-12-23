from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from frontierlm.db.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, str_enum


class ImportStatus(StrEnum):
    UPLOADING = "uploading"  # waiting for file uploads to complete
    INSPECTING = "inspecting"  # worker is reading the source and profiling it
    CONFIGURING = "configuring"  # inspected; user reviews mapping / sampling
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_STATUSES = (ImportStatus.INSPECTING, ImportStatus.QUEUED, ImportStatus.PROCESSING)


class SourceType(StrEnum):
    UPLOAD = "upload"
    URL = "url"
    HUGGINGFACE = "huggingface"
    DATASET_VERSION = "dataset_version"  # derive a smaller dataset from an existing version


class DatasetImport(UUIDPrimaryKey, Timestamps, Base):
    """One import attempt: source → inspection → recipe → normalized dataset version."""

    __tablename__ = "dataset_imports"
    __table_args__ = (Index("ix_dataset_imports_status_created", "status", "created_at"),)

    name: Mapped[str] = mapped_column(String(300))
    status: Mapped[ImportStatus] = mapped_column(str_enum(ImportStatus), default=ImportStatus.UPLOADING)
    source_type: Mapped[SourceType] = mapped_column(str_enum(SourceType))
    source: Mapped[dict[str, Any]] = mapped_column(default=dict)  # repo/config/url/version_id…
    files: Mapped[list[Any]] = mapped_column(default=list)  # uploaded files and their storage keys
    source_revision: Mapped[str | None] = mapped_column(String(200))

    inspection: Mapped[dict[str, Any]] = mapped_column(default=dict)  # data files, schema, preview rows
    suggestion: Mapped[dict[str, Any]] = mapped_column(default=dict)  # suggested recipe + notes
    mapping: Mapped[dict[str, Any]] = mapped_column(default=dict)  # recipe actually used
    sampling: Mapped[dict[str, Any]] = mapped_column(default=dict)  # incl. the resolved seed
    validation: Mapped[dict[str, Any]] = mapped_column(default=dict)  # policy
    target: Mapped[dict[str, Any]] = mapped_column(default=dict)  # dataset name / slug

    progress: Mapped[dict[str, Any]] = mapped_column(default=dict)  # stage, counters, rate
    report: Mapped[dict[str, Any]] = mapped_column(default=dict)  # validation + sampling results
    error: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(String(50))

    attempts: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    lease_owner: Mapped[str | None] = mapped_column(String(200))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    collection: Mapped[dict[str, Any]] = mapped_column(default=dict)  # ZIP collection plan (editable)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(default=dict)  # completed stages, for resuming
    collection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_collections.id", ondelete="SET NULL", use_alter=True)
    )
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"))
    dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="SET NULL")
    )


class DatasetAsset(UUIDPrimaryKey, CreatedAt, Base):
    """A media file, stored once by content hash and shared across samples and datasets."""

    __tablename__ = "dataset_assets"

    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # image | audio | video | pdf
    mime: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(BigInteger)
    storage_key: Mapped[str] = mapped_column(String(500))
    original_name: Mapped[str | None] = mapped_column(String(500))
