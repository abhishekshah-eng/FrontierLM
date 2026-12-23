from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from frontierlm.db.base import Base, CreatedAt, UUIDPrimaryKey, str_enum


class DatasetVersionStatus(StrEnum):
    IMPORTING = "importing"
    READY = "ready"
    FAILED = "failed"


class Dataset(UUIDPrimaryKey, CreatedAt, Base):
    """A benchmark dataset (e.g. MMLU). Content lives in immutable DatasetVersions."""

    __tablename__ = "datasets"

    slug: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    task_type: Mapped[str] = mapped_column(String(50))  # e.g. multiple_choice
    modality: Mapped[str] = mapped_column(String(30), default="text")
    category: Mapped[str] = mapped_column(String(50), default="knowledge")  # BenchLM-style category
    source: Mapped[dict[str, Any]] = mapped_column(default=dict)
    loader: Mapped[str] = mapped_column(String(50))

    versions: Mapped[list[DatasetVersion]] = relationship(
        back_populates="dataset", order_by="DatasetVersion.version.desc()"
    )


class DatasetVersion(UUIDPrimaryKey, CreatedAt, Base):
    """Immutable snapshot of a dataset. Once READY it never changes."""

    __tablename__ = "dataset_versions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "version"),
        UniqueConstraint("dataset_id", "checksum"),
    )

    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[DatasetVersionStatus] = mapped_column(
        str_enum(DatasetVersionStatus), default=DatasetVersionStatus.IMPORTING
    )
    source_revision: Mapped[str | None] = mapped_column(String(100))
    checksum: Mapped[str | None] = mapped_column(String(64))
    storage_uri: Mapped[str | None] = mapped_column(String(500))
    num_samples: Mapped[int] = mapped_column(Integer, default=0)
    splits: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"test": 14042, ...}
    subsets: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"anatomy": {"category":..}}
    import_options: Mapped[dict[str, Any]] = mapped_column(default=dict)  # full provenance
    error: Mapped[str | None] = mapped_column(Text)
    task_type: Mapped[str | None] = mapped_column(String(50))
    import_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_imports.id", ondelete="SET NULL", use_alter=True)
    )
    parent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="SET NULL")
    )

    dataset: Mapped[Dataset] = relationship(back_populates="versions")


class DatasetSample(UUIDPrimaryKey, Base):
    """One normalized item of a dataset version (question + reference answer)."""

    __tablename__ = "dataset_samples"
    __table_args__ = (
        UniqueConstraint("dataset_version_id", "external_id"),
        Index("ix_dataset_samples_version_split_subset", "dataset_version_id", "split", "subset"),
    )

    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="CASCADE")
    )
    split: Mapped[str] = mapped_column(String(50))
    ordinal: Mapped[int] = mapped_column(Integer)
    external_id: Mapped[str] = mapped_column(String(200))
    subset: Mapped[str | None] = mapped_column(String(100))  # e.g. MMLU subject
    category: Mapped[str | None] = mapped_column(String(100))  # e.g. STEM
    input: Mapped[dict[str, Any]] = mapped_column()
    reference: Mapped[dict[str, Any]] = mapped_column()
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", default=dict)
    task_type: Mapped[str | None] = mapped_column(String(50))
    # [{asset_id, sha256, kind, mime, role, size}] — files live in object storage (dataset_assets)
    assets: Mapped[list[Any]] = mapped_column(default=list, server_default="[]")
