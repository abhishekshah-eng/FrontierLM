"""Model registry. Identity (Model) ≠ where it runs (Deployment). Sampling lives in inference_configs."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import Boolean, Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from frontierlm.db.base import Base, CreatedAt, UUIDPrimaryKey, str_enum


class ModelType(StrEnum):
    PROPRIETARY = "proprietary"
    OPEN_WEIGHT = "open_weight"


class Pathway(StrEnum):
    API = "api"
    GPU = "gpu"


class Model(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "models"

    slug: Mapped[str] = mapped_column(String(100), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    provider: Mapped[str] = mapped_column(String(100))  # google, openai, anthropic, meta, qwen…
    family: Mapped[str | None] = mapped_column(String(100))
    model_type: Mapped[ModelType] = mapped_column(str_enum(ModelType), default=ModelType.PROPRIETARY)
    context_window: Mapped[int | None] = mapped_column(Integer)
    input_price_per_mtok: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    output_price_per_mtok: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    release_date: Mapped[date | None] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text, default="")
    capabilities: Mapped[dict[str, Any]] = mapped_column(default=dict, server_default="{}")
    metadata_: Mapped[dict[str, Any]] = mapped_column("metadata", default=dict)

    deployments: Mapped[list[Deployment]] = relationship(back_populates="model")


class Deployment(UUIDPrimaryKey, CreatedAt, Base):
    """Where/how a model is reached: a provider API, or a vLLM endpoint on our GPUs."""

    __tablename__ = "deployments"

    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("models.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(150), unique=True)
    pathway: Mapped[Pathway] = mapped_column(str_enum(Pathway), default=Pathway.API)
    adapter: Mapped[str] = mapped_column(String(50))  # gemini | openai_compatible | …
    provider_model_id: Mapped[str] = mapped_column(String(200))
    endpoint_url: Mapped[str | None] = mapped_column(String(500))
    credential_ref: Mapped[str | None] = mapped_column(String(100))  # env var NAME, never the secret
    rate_limit_rpm: Mapped[int | None] = mapped_column(Integer)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=4)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)  # hardware, quantization, …

    model: Mapped[Model] = relationship(back_populates="deployments")


class Credential(UUIDPrimaryKey, CreatedAt, Base):
    """An API key entered in the UI, encrypted at rest. Deployments point at it with
    ``credential_ref = "cred:<id>"``; the key itself is never returned by the API."""

    __tablename__ = "credentials"

    provider: Mapped[str] = mapped_column(String(50))
    ciphertext: Mapped[str] = mapped_column(Text)
    hint: Mapped[str] = mapped_column(String(20))  # '••••abcd', safe to show


class AppSetting(Base):
    """Instance-wide values the app generates for itself (e.g. the credential encryption key)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
