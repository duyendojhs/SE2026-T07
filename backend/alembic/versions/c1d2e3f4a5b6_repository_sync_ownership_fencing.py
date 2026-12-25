"""Add sync_owner_token and sync_heartbeat_at for exclusive sync fencing (#347)."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c1d2e3f4a5b6"
down_revision: str | Sequence[str] | None = "b9e8d7c6a502"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "repositories",
        sa.Column("sync_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "repositories",
        sa.Column("sync_owner_token", sa.Uuid(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("repositories", "sync_owner_token")
    op.drop_column("repositories", "sync_heartbeat_at")
