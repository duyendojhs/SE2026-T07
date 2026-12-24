"""purge legacy pulse responses before separate pulse consent exists (#188)

Revision ID: f4a5b6c7d8e9
Revises: a3b4c5d6e7f8
Create Date: 2026-12-21

Before scope ``pulse`` existed, members could not have granted separate
Pulse consent. On rollout, purge all existing ``pulse_responses`` so only
rows submitted with an active pulse grant remain. Irreversible (no schema
change).
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f4a5b6c7d8e9"
down_revision: str | Sequence[str] | None = "a3b4c5d6e7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Purge pulse responses collected before separate Pulse consent."""
    op.execute("DELETE FROM pulse_responses")


def downgrade() -> None:
    """Irreversible data purge; no schema change to revert."""
