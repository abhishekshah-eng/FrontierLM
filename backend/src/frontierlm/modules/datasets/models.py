from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, Text, UniqueConstraint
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

    collection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_collections.id", ondelete="SET NULL"), index=True
    )
    collection_path: Mapped[str | None] = mapped_column(Text)  # dataset root folder in the archive
    # the dataset folder directly above this one (hierarchy only: a parent doesn't own its
    # children's files). The collection's root dataset has none; walk parents to reach it.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL"), index=True
    )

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
    split: Mapped[str] = mapped_column(String(200))  # collection imports: the JSONL file's name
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
    source_file: Mapped[str | None] = mapped_column(Text)  # e.g. archive path of the JSONL file
    source_line: Mapped[int | None] = mapped_column(Integer)


class DatasetCollection(UUIDPrimaryKey, CreatedAt, Base):
    """A group of datasets imported together (one ZIP archive → several datasets)."""

    __tablename__ = "dataset_collections"

    slug: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    import_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_imports.id", ondelete="SET NULL", use_alter=True)
    )
    source: Mapped[dict[str, Any]] = mapped_column(default=dict)  # archive name, key, sha256, size
    summary: Mapped[dict[str, Any]] = mapped_column(default=dict)  # counts, folders, report
    root_path: Mapped[str | None] = mapped_column(Text)  # the collection's top folder in the archive
    manifest_uri: Mapped[str | None] = mapped_column(String(500))  # collection.yaml in the object store


class DatasetFile(UUIDPrimaryKey, Base):
    """Every file of a collection, under its original archive path and its owning dataset.

    Bytes live once in object storage (``dataset_assets``, keyed by content hash); this row keeps the
    logical folder hierarchy, so identical content under two paths is two rows, one blob.
    """

    __tablename__ = "dataset_files"
    __table_args__ = (
        UniqueConstraint("collection_id", "path"),
        Index("ix_dataset_files_dataset_dir", "dataset_id", "dir"),
    )

    collection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dataset_collections.id", ondelete="CASCADE"))
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("datasets.id", ondelete="SET NULL"))
    dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="SET NULL"), index=True
    )
    path: Mapped[str] = mapped_column(Text)  # original archive path
    rel_path: Mapped[str] = mapped_column(Text)  # relative to the dataset root (or the archive)
    dir: Mapped[str] = mapped_column(Text)  # folder of rel_path ('' = top)
    name: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(20))  # data | asset | metadata | data_unsupported | ignored
    note: Mapped[str | None] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    kind: Mapped[str | None] = mapped_column(String(20))
    mime: Mapped[str | None] = mapped_column(String(100))
    asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dataset_assets.id", ondelete="SET NULL"))
    ref_count: Mapped[int] = mapped_column(Integer, default=0)


class AssetReference(UUIDPrimaryKey, Base):
    """The persistent map: original reference → how it matched → file → stored asset."""

    __tablename__ = "asset_references"
    __table_args__ = (
        UniqueConstraint("dataset_version_id", "ref_hash"),
        Index("ix_asset_references_version_status", "dataset_version_id", "status"),
    )

    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="CASCADE")
    )
    ref_hash: Mapped[str] = mapped_column(String(64))  # sha256 of (reference, record folder)
    reference: Mapped[str] = mapped_column(Text)
    record_dir: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30))
    method: Mapped[str] = mapped_column(String(300), default="")
    path: Mapped[str | None] = mapped_column(Text)  # matched archive path
    sha256: Mapped[str | None] = mapped_column(String(64))
    asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dataset_assets.id", ondelete="SET NULL"))
    candidates: Mapped[list[Any]] = mapped_column(default=list)
    hint: Mapped[str | None] = mapped_column(Text)
    occurrences: Mapped[int] = mapped_column(Integer, default=0)
