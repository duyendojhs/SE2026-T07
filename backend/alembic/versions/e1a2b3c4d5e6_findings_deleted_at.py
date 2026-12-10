"""findings soft-delete column for retention (issue #70)

Revision ID: e1a2b3c4d5e6
Revises: d9e2f3a4b5c6
Create Date: 2026-12-10

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e1a2b3c4d5e6'
down_revision: str | Sequence[str] | None = 'd9e2f3a4b5c6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('findings',
                  sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('findings', 'deleted_at')
