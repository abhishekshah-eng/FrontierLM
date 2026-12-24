from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from frontierlm.db.base import Base, CreatedAt, Timestamps, UUIDPrimaryKey

if TYPE_CHECKING:
    from frontierlm.modules.registry.models import Model


class PromptTemplate(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "prompt_templates"

    slug: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    task_type: Mapped[str] = mapped_column(String(50))
    # The model this prompt is written for; optional and changeable (prompts can be generic).
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("models.id", ondelete="SET NULL"), index=True
    )

    versions: Mapped[list[PromptVersion]] = relationship(
        back_populates="template", order_by="PromptVersion.version.desc()"
    )
    model: Mapped[Model | None] = relationship("Model", lazy="raise")


class PromptVersion(UUIDPrimaryKey, CreatedAt, Base):
    """Prompt content. Saving creates a new version; a version no experiment has used yet may be
    edited in place (``edited_at``). Once used it is frozen, so results keep pointing at the text
    they ran with."""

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
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    template: Mapped[PromptTemplate] = relationship(back_populates="versions")
