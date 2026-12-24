"""merge the collection-hierarchy and provider-credentials branches

The two features were built in parallel from 2d72a01fb00f; this joins their heads.

Revision ID: 5e8a2c7f1b30
Revises: b41f0d2c9e7a, 7c3e9a1d4b52
Create Date: 2026-12-24 14:00:00+00:00
"""

from collections.abc import Sequence

revision: str = "5e8a2c7f1b30"
down_revision: str | Sequence[str] | None = ("b41f0d2c9e7a", "7c3e9a1d4b52")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
