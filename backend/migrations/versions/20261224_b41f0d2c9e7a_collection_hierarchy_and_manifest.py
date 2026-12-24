"""collection hierarchy (dataset parents), collection root and manifest, longer split names

Revision ID: b41f0d2c9e7a
Revises: d6614c4356d6
Create Date: 2026-12-24 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b41f0d2c9e7a"
down_revision: str | None = "d6614c4356d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("datasets", sa.Column("parent_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_datasets_parent_id_datasets"),
        "datasets",
        "datasets",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_datasets_parent_id"), "datasets", ["parent_id"], unique=False)
    op.add_column("dataset_collections", sa.Column("root_path", sa.Text(), nullable=True))
    op.add_column("dataset_collections", sa.Column("manifest_uri", sa.String(length=500), nullable=True))
    # split names are file names for collection imports (widening keeps every existing value)
    op.alter_column(
        "dataset_samples", "split", type_=sa.String(length=200), existing_type=sa.String(length=50)
    )
    # existing collections: their top folder was stored as the archive wrapper
    op.execute(
        "UPDATE dataset_collections SET root_path = source->>'wrapper' "
        "WHERE root_path IS NULL AND source ? 'wrapper'"
    )


def downgrade() -> None:
    op.alter_column(
        "dataset_samples", "split", type_=sa.String(length=50), existing_type=sa.String(length=200)
    )
    op.drop_column("dataset_collections", "manifest_uri")
    op.drop_column("dataset_collections", "root_path")
    op.drop_index(op.f("ix_datasets_parent_id"), table_name="datasets")
    op.drop_constraint(op.f("fk_datasets_parent_id_datasets"), "datasets", type_="foreignkey")
    op.drop_column("datasets", "parent_id")
