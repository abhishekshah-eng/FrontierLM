from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from frontierlm.db.base import Base, CreatedAt, UUIDPrimaryKey


class PromptTemplate(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "prompt_templates"

    slug: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    task_type: Mapped[str] = mapped_column(String(50))

    versions: Mapped[list[PromptVersion]] = relationship(
        back_populates="template", order_by="PromptVersion.version.desc()"
    )


class PromptVersion(UUIDPrimaryKey, CreatedAt, Base):
    """Immutable prompt content. Editing a prompt creates a new version."""

    __tablename__ = "prompt_versions"
    __table_args__ = (
        UniqueConstraint("template_id", "version"),
        UniqueConstraint("template_id", "checksum"),
    )

    template_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prompt_templates.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    system_prompt: Mapped[str | None] = mapped_column(Text)
    user_template: Mapped[str] = mapped_column(Text)
    default_num_shots: Mapped[int] = mapped_column(Integer, default=0)
    variables: Mapped[list[Any]] = mapped_column(default=list)
    notes: Mapped[str] = mapped_column(Text, default="")
    checksum: Mapped[str] = mapped_column(String(64))

    template: Mapped[PromptTemplate] = relationship(back_populates="versions")
