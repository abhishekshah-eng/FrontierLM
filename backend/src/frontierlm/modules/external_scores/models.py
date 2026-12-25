"""Benchmark results published by others (labs, benchmark maintainers, independent evaluators).

Nothing here is measured by us. Every score row names who ran it and links to where it was
published; how a source is read lives in its config (``configs/external/sources/*.yaml``), and
benchmark names, categories and units live in the catalog (``configs/external/catalog.yaml``),
both synced into these tables and editable through the API.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from frontierlm.db.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey, str_enum

if TYPE_CHECKING:
    from frontierlm.modules.registry.models import Model


class Provenance(StrEnum):
    """Who published a result. Mirrors how independent the number is."""

    LAB = "lab"  # the model's developer (model card, system card, launch post)
    BENCHMARK = "benchmark"  # the benchmark's own leaderboard
    INDEPENDENT = "independent"  # a third-party evaluator that ran the model itself
    THIRD_PARTY = "third_party"  # one lab's chart that includes another lab's model
    UPSTREAM = "upstream"  # carried from a public page, not yet matched to its original table


# Results that count as independent evidence (used for the "best verified" reference row).
VERIFIED = (Provenance.BENCHMARK, Provenance.INDEPENDENT)


class MatchState(StrEnum):
    NONE = "none"  # not linked to one of our models
    AUTO = "auto"  # linked because a name matched exactly
    MANUAL = "manual"  # linked (or confirmed) by a person
    IGNORED = "ignored"  # a person said: not one of ours


class SyncStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ExternalCategory(Base):
    __tablename__ = "external_categories"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    label: Mapped[str] = mapped_column(String(100))
    position: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text, default="")


class ExternalLab(Base):
    """A model developer: the names sources use for it, its official domains (a result linked to one
    of them is lab-reported) and its logo."""

    __tablename__ = "external_labs"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    aliases: Mapped[list[Any]] = mapped_column(default=list)
    domains: Mapped[list[Any]] = mapped_column(default=list)
    model_patterns: Mapped[list[Any]] = mapped_column(default=list, server_default=text("'[]'::jsonb"))
    logo: Mapped[str | None] = mapped_column(String(500))
    homepage: Mapped[str | None] = mapped_column(String(500))


class ExternalSource(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "external_sources"

    slug: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    connector: Mapped[str] = mapped_column(String(50))  # csv_archive | json_api | huggingface_rows | …
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    credential_ref: Mapped[str | None] = mapped_column(String(100))  # env var NAME, never the key
    # a key entered in the UI (encrypted in `credentials`); wins over the env var
    credential_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("credentials.id", ondelete="SET NULL"))
    credential_url: Mapped[str | None] = mapped_column(String(500))  # where to get a key
    homepage: Mapped[str | None] = mapped_column(String(500))
    logo: Mapped[str | None] = mapped_column(String(500))  # official mark, served by the web app
    license: Mapped[str | None] = mapped_column(String(200))
    citation: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    default_provenance: Mapped[Provenance] = mapped_column(str_enum(Provenance))
    runner: Mapped[str | None] = mapped_column(String(200))  # "Artificial Analysis", "Epoch AI"
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    schedule_hours: Mapped[int | None] = mapped_column(Integer)  # None = only on demand
    origin: Mapped[str] = mapped_column(String(300), default="api")  # repo:<path> | api
    checksum: Mapped[str] = mapped_column(String(64), default="")
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[SyncStatus | None] = mapped_column(str_enum(SyncStatus))
    last_error: Mapped[str | None] = mapped_column(Text)
    last_stats: Mapped[dict[str, Any]] = mapped_column(default=dict)


class ExternalBenchmark(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "external_benchmarks"

    key: Mapped[str] = mapped_column(String(150), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(
        ForeignKey("external_categories.key", ondelete="SET NULL", onupdate="CASCADE"), index=True
    )
    unit: Mapped[str] = mapped_column(String(30), default="%")  # % | elo | index | score | <noun>
    lower_is_better: Mapped[bool] = mapped_column(Boolean, default=False)
    description: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str | None] = mapped_column(String(500))
    ranking_weight: Mapped[float | None] = mapped_column(Numeric(6, 4))  # None = shown only
    aliases: Mapped[list[Any]] = mapped_column(default=list)  # "<source>:<source key>"
    origin: Mapped[str] = mapped_column(String(20), default="discovered")  # catalog | discovered | manual
    edited: Mapped[bool] = mapped_column(Boolean, default=False)  # a person changed it: sync keeps hands off


class ExternalModel(UUIDPrimaryKey, Timestamps, Base):
    """A model as one source names it, optionally linked to one of our models."""

    __tablename__ = "external_models"
    __table_args__ = (UniqueConstraint("source_id", "key"),)

    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("external_sources.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(300))
    name: Mapped[str] = mapped_column(String(300))
    lab: Mapped[str | None] = mapped_column(String(200))
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("models.id", ondelete="SET NULL"), index=True
    )
    match: Mapped[MatchState] = mapped_column(str_enum(MatchState), default=MatchState.NONE)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    source: Mapped[ExternalSource] = relationship(lazy="raise")
    model: Mapped[Model | None] = relationship(lazy="raise")


class ExternalScore(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "external_scores"
    __table_args__ = (UniqueConstraint("source_id", "benchmark_id", "external_model_id", "setting"),)

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("external_sources.id", ondelete="CASCADE"), index=True
    )
    benchmark_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("external_benchmarks.id", ondelete="CASCADE"), index=True
    )
    external_model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("external_models.id", ondelete="CASCADE"), index=True
    )
    setting: Mapped[str] = mapped_column(String(300), default="")  # agent, effort, style control…
    value: Mapped[float] = mapped_column(Float)
    stderr: Mapped[float | None] = mapped_column(Float)
    provenance: Mapped[Provenance] = mapped_column(str_enum(Provenance))
    runner: Mapped[str | None] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(1000))
    source_label: Mapped[str | None] = mapped_column(String(300))
    notes: Mapped[str] = mapped_column(Text, default="")
    as_of: Mapped[date | None] = mapped_column(Date)
    raw: Mapped[dict[str, Any]] = mapped_column(default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    benchmark: Mapped[ExternalBenchmark] = relationship(lazy="raise")
    external_model: Mapped[ExternalModel] = relationship(lazy="raise")
    source: Mapped[ExternalSource] = relationship(lazy="raise")


class ExternalSyncRun(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "external_sync_runs"

    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("external_sources.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[SyncStatus] = mapped_column(str_enum(SyncStatus), default=SyncStatus.QUEUED)
    trigger: Mapped[str] = mapped_column(String(20), default="manual")  # manual | schedule | cli
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stats: Mapped[dict[str, Any]] = mapped_column(default=dict)
    error: Mapped[str | None] = mapped_column(Text)
