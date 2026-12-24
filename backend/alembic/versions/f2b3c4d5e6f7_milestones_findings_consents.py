"""issue milestones, nullable finding repo and consent history (issues #144, #145)

Revision ID: f2b3c4d5e6f7
Revises: e1a2b3c4d5e6
Create Date: 2026-12-16

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2b3c4d5e6f7"
down_revision: str | Sequence[str] | None = "e1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSENT_UNIQUE = "consents_member_id_scope_item_consent_version_key"
CONSENT_ACTIVE_INDEX = "uq_consents_active_scope"


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("issues", sa.Column("milestone_number", sa.Integer(), nullable=True))
    op.add_column(
        "issues",
        sa.Column("milestone_title", sqlmodel.sql.sqltypes.AutoString(length=300), nullable=True),
    )
    op.add_column("issues", sa.Column("milestone_due_on", sa.Date(), nullable=True))
    op.add_column(
        "issues", sa.Column("milestone_assigned_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.alter_column("findings", "repo_id", existing_type=sa.Uuid(), nullable=True)
    op.execute(f"ALTER TABLE consents DROP CONSTRAINT IF EXISTS {CONSENT_UNIQUE}")
    op.create_index(
        CONSENT_ACTIVE_INDEX,
        "consents",
        ["member_id", "scope_item", "consent_version"],
        unique=True,
        postgresql_where=sa.text("withdrawn_at IS NULL"),
        sqlite_where=sa.text("withdrawn_at IS NULL"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(CONSENT_ACTIVE_INDEX, table_name="consents")
    op.create_unique_constraint(
        CONSENT_UNIQUE, "consents", ["member_id", "scope_item", "consent_version"]
    )
    op.alter_column("findings", "repo_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_column("issues", "milestone_assigned_at")
    op.drop_column("issues", "milestone_due_on")
    op.drop_column("issues", "milestone_title")
    op.drop_column("issues", "milestone_number")
