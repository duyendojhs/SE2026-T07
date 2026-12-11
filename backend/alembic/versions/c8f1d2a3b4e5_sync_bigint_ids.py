"""GitHub IDs to BIGINT (live sync overflowed INTEGER, issue #36)

Revision ID: c8f1d2a3b4e5
Revises: b7e4a91c2d08
Create Date: 2026-12-10

GitHub node IDs now exceed signed 32-bit range (e.g. 6914673378),
so every github_id / installation_id column must be BIGINT.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c8f1d2a3b4e5'
down_revision: str | Sequence[str] | None = 'b7e4a91c2d08'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = [
    ('installations', 'installation_id'),
    ('repositories', 'github_id'),
    ('members', 'github_id'),
    ('issues', 'github_id'),
    ('pull_requests', 'github_id'),
    ('pr_reviews', 'github_id'),
    ('comments', 'github_id'),
]


def upgrade() -> None:
    """Upgrade schema."""
    for table, column in COLUMNS:
        op.alter_column(table, column,
                        existing_type=sa.Integer(),
                        type_=sa.BigInteger(),
                        existing_nullable=False)


def downgrade() -> None:
    """Downgrade schema."""
    for table, column in COLUMNS:
        op.alter_column(table, column,
                        existing_type=sa.BigInteger(),
                        type_=sa.Integer(),
                        existing_nullable=False)
