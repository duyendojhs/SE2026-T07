"""merge consent lifecycle and audit chain heads

Revision ID: e6f7a8b9c0d1
Revises: a5b6c7d8e9f0, d5e6f7a8b9c0
Create Date: 2026-12-21 17:24:21.986049

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "e6f7a8b9c0d1"
down_revision: str | Sequence[str] | None = ("a5b6c7d8e9f0", "d5e6f7a8b9c0")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""


def downgrade() -> None:
    """Downgrade schema."""
