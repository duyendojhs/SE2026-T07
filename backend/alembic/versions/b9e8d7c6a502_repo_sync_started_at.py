"""Add repositories.sync_started_at for stale-sync recovery."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b9e8d7c6a502"
down_revision: str | Sequence[str] | None = "a8d7c6e5f401"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "repositories",
        sa.Column("sync_started_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("repositories", "sync_started_at")
