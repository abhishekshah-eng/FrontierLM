"""prompts: optional model link, updated_at, in-place edits of unused versions

Revision ID: 9b1d4e6a2f83
Revises: 7c3e9a1d4b52
Create Date: 2026-12-24 16:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9b1d4e6a2f83"
down_revision: str | None = "7c3e9a1d4b52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("prompt_templates", sa.Column("model_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_prompt_templates_model_id_models"),
        "prompt_templates",
        "models",
        ["model_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_prompt_templates_model_id"), "prompt_templates", ["model_id"])
    op.add_column(
        "prompt_templates",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.add_column("prompt_versions", sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("prompt_versions", "edited_at")
    op.drop_column("prompt_templates", "updated_at")
    op.drop_index(op.f("ix_prompt_templates_model_id"), table_name="prompt_templates")
    op.drop_constraint(op.f("fk_prompt_templates_model_id_models"), "prompt_templates", type_="foreignkey")
    op.drop_column("prompt_templates", "model_id")
