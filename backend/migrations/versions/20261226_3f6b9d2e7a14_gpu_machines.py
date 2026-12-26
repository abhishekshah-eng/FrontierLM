"""gpu machines and machine checks

Revision ID: 3f6b9d2e7a14
Revises: 7c3e9a1d4b52
Create Date: 2026-12-26 10:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "3f6b9d2e7a14"
down_revision: str | None = "7c3e9a1d4b52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "gpu_machines",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=100), nullable=False),
        sa.Column("auth_method", sa.String(length=16), nullable=False),
        sa.Column("credential_id", sa.Uuid(), nullable=True),
        sa.Column("key_fingerprint", sa.String(length=100), nullable=True),
        sa.Column("host_key", sa.Text(), nullable=False),
        sa.Column("host_key_fingerprint", sa.String(length=100), nullable=False),
        sa.Column("workspace", sa.String(length=500), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "new",
                "checking",
                "ready",
                "warning",
                "unusable",
                "unreachable",
                name="machinestatus",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("facts", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=200), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["credential_id"],
            ["credentials.id"],
            name=op.f("fk_gpu_machines_credential_id_credentials"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gpu_machines")),
        sa.UniqueConstraint("name", name=op.f("uq_gpu_machines_name")),
    )
    op.create_table(
        "gpu_machine_checks",
        sa.Column("machine_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued", "running", "completed", "failed", name="checkstatus", native_enum=False, length=32
            ),
            nullable=False,
        ),
        sa.Column("result", sa.String(length=16), nullable=True),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["machine_id"],
            ["gpu_machines.id"],
            name=op.f("fk_gpu_machine_checks_machine_id_gpu_machines"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gpu_machine_checks")),
    )
    op.create_index(op.f("ix_gpu_machine_checks_machine_id"), "gpu_machine_checks", ["machine_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_gpu_machine_checks_machine_id"), table_name="gpu_machine_checks")
    op.drop_table("gpu_machine_checks")
    op.drop_table("gpu_machines")
