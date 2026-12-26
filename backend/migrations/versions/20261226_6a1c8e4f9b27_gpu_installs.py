"""vllm installs on gpu machines

Revision ID: 6a1c8e4f9b27
Revises: 3f6b9d2e7a14
Create Date: 2026-12-26 14:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6a1c8e4f9b27"
down_revision: str | None = "3f6b9d2e7a14"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "gpu_installs",
        sa.Column("machine_id", sa.Uuid(), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("accelerator", sa.String(length=50), nullable=False),
        sa.Column("version", sa.String(length=200), nullable=False),
        sa.Column("target", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "completed",
                "failed",
                "cancelling",
                "cancelled",
                "removed",
                name="installstatus",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("log", sa.Text(), server_default="", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("pgid", sa.Integer(), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=200), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["machine_id"],
            ["gpu_machines.id"],
            name=op.f("fk_gpu_installs_machine_id_gpu_machines"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gpu_installs")),
    )
    op.create_index(op.f("ix_gpu_installs_machine_id"), "gpu_installs", ["machine_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_gpu_installs_machine_id"), table_name="gpu_installs")
    op.drop_table("gpu_installs")
