from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from frontierlm.db.base import Base, CreatedAt, UUIDPrimaryKey


class InferenceConfig(UUIDPrimaryKey, CreatedAt, Base):
    """One immutable version of a YAML inference config.

    ``config_key`` (= file name without .yaml) identifies the config across versions; changing the
    content creates version N+1, so experiments always reference exactly what they ran with.
    The raw YAML is kept alongside the parsed settings — configs are small, so Postgres is the
    single store (no object storage round-trip, transactional with the rest of the registry).
    """

    __tablename__ = "inference_configs"
    __table_args__ = (UniqueConstraint("config_key", "version"),)

    config_key: Mapped[str] = mapped_column(String(150), index=True)
    model_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("models.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list[Any]] = mapped_column(default=list)
    params: Mapped[dict[str, Any]] = mapped_column()  # GenerationSettings
    provider_options: Mapped[dict[str, Any]] = mapped_column(default=dict)
    yaml_source: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(300), default="api")  # repo:<path> | api | legacy
    checksum: Mapped[str] = mapped_column(String(64))

    model: Mapped["Model | None"] = relationship()  # type: ignore[name-defined]  # noqa: F821, UP037
