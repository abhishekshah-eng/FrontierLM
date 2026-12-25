from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl, SecretStr

from frontierlm.modules.external_scores.models import MatchState, Provenance, SyncStatus


class LabOut(BaseModel):
    key: str
    name: str
    logo: str | None = None
    homepage: str | None = None


class SourceBrief(BaseModel):
    slug: str
    name: str
    logo: str | None = None
    homepage: str | None = None


class SourceOut(SourceBrief):
    id: uuid.UUID
    connector: str
    description: str
    license: str | None
    citation: str
    runner: str | None
    default_provenance: Provenance
    credential_ref: str | None
    credential_configured: bool
    credential_url: str | None = None
    needs_key: bool = False
    key_source: Literal["stored", "env"] | None = None  # a key entered in the UI, or the env var
    key_hint: str | None = None  # '••••a91f' or the env var's name; never the key
    enabled: bool
    schedule_hours: int | None
    origin: str
    last_sync_at: datetime | None
    last_status: SyncStatus | None
    last_error: str | None
    last_stats: dict[str, Any]
    scores: int = 0
    models: int = 0
    linked_models: int = 0
    next_sync_at: datetime | None = None


class SourceKeyIn(BaseModel):
    api_key: SecretStr  # length checked in keys.save, so a rejected key is never echoed back


class SourcePatch(BaseModel):
    enabled: bool | None = None
    schedule_hours: int | None = Field(None, ge=1, le=24 * 30)
    clear_schedule: bool = False


class SyncRunOut(BaseModel):
    id: uuid.UUID
    status: SyncStatus
    trigger: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    stats: dict[str, Any]
    error: str | None


class CategoryOut(BaseModel):
    key: str
    label: str
    description: str = ""


class BenchmarkOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    category: str | None
    unit: str
    lower_is_better: bool
    description: str
    url: str | None
    ranking_weight: float | None
    aliases: list[str]
    origin: str
    edited: bool
    scores: int = 0


class BenchmarkPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    category: str | None = None
    clear_category: bool = False
    unit: str | None = Field(None, min_length=1, max_length=30)
    lower_is_better: bool | None = None
    url: str | None = None
    ranking_weight: float | None = Field(None, ge=0, le=1)
    clear_ranking_weight: bool = False


class OurModelBrief(BaseModel):
    slug: str
    display_name: str
    provider: str


class ExternalModelOut(BaseModel):
    id: uuid.UUID
    source: SourceBrief
    key: str
    name: str
    lab: str | None
    match: MatchState
    model: OurModelBrief | None
    suggestion: OurModelBrief | None = None
    scores: int = 0


class LinkBody(BaseModel):
    model_slug: str | None = Field(None, description="Our model; null unlinks")
    ignore: bool = False


class BestRow(BaseModel):
    value: float
    model_name: str
    model_slug: str | None  # ours, when the best row is one of our models
    source: str


class LedgerRow(BaseModel):
    id: uuid.UUID
    benchmark: BenchmarkOut
    value: float
    stderr: float | None
    setting: str
    provenance: Provenance
    runner: str | None
    runner_lab: LabOut | None
    source: SourceBrief
    source_url: str | None
    source_label: str | None
    notes: str
    as_of: date | None
    external_name: str
    best: BestRow | None
    gap: float | None  # how far behind the best verified row (in the benchmark's unit)
    counts: bool
    weight: float | None
    editable: bool


class LedgerGroup(BaseModel):
    key: str
    label: str
    description: str = ""
    rows: list[LedgerRow]


class LedgerOut(BaseModel):
    model: OurModelBrief
    lab: LabOut | None
    results: int
    benchmarks: int
    sources: list[SourceOut]
    last_synced_at: datetime | None
    groups: list[LedgerGroup]
    lab_reported: list[LedgerRow]
    pending_suggestions: int


class ManualScoreIn(BaseModel):
    model_slug: str
    benchmark_key: str | None = Field(None, description="An existing benchmark, or…")
    benchmark_name: str | None = Field(None, max_length=200, description="…a new one by name")
    category: str | None = None
    unit: str = Field("%", max_length=30)
    lower_is_better: bool = False
    value: float
    setting: str = Field("", max_length=300)
    provenance: Provenance = Provenance.LAB
    runner: str = Field(min_length=1, max_length=200, description="The lab or team that published the number")
    source_url: HttpUrl
    source_label: str | None = Field(None, max_length=300)
    as_of: date | None = None
    notes: str = Field("", max_length=2000)
