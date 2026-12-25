"""external lab model patterns

Revision ID: 8e4a1c6d2b57
Revises: 6d3f9b2c8e47
Create Date: 2026-12-25 22:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8e4a1c6d2b57"
down_revision: str | None = "6d3f9b2c8e47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "external_labs",
        sa.Column(
            "model_patterns",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("external_labs", "model_patterns")
