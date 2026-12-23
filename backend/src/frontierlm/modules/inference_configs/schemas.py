from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from frontierlm.core.schemas import ORMModel


class ConfigModelBrief(ORMModel):
    id: uuid.UUID
    slug: str
    display_name: str
    provider: str


class InferenceConfigOut(ORMModel):
    id: uuid.UUID
    config_key: str
    version: int
    name: str
    description: str
    tags: list[str]
    model: ConfigModelBrief | None
    params: dict[str, Any]
    provider_options: dict[str, Any]
    yaml_source: str
    source: str
    checksum: str
    created_at: datetime
    num_versions: int = 1


class InferenceConfigDetail(BaseModel):
    latest: InferenceConfigOut
    versions: list[InferenceConfigOut]


class ConfigYaml(BaseModel):
    yaml: str = Field(..., min_length=1, description="The YAML document")


class ConfigValidation(BaseModel):
    valid: bool
    errors: list[str] = []
    config_key: str | None = None
    model: str | None = None
    normalized: dict[str, Any] | None = None
    current_version: int | None = None
    changed: bool | None = Field(None, description="False if identical to the current version")


class SyncItemOut(BaseModel):
    file: str
    config_key: str | None
    status: str
    version: int | None
    errors: list[str] | None
