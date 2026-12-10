"""AI-signal columns and consent records (ADR-013, issue #49)

Revision ID: b7e4a91c2d08
Revises: 3ffc12e866fb
Create Date: 2026-12-10

"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b7e4a91c2d08'
down_revision: str | Sequence[str] | None = '3ffc12e866fb'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('pull_requests',
                  sa.Column('ai_signal', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('pull_requests',
                  sa.Column('ai_signal_reason', sqlmodel.sql.sqltypes.AutoString(length=20), nullable=True))
    op.add_column('commits',
                  sa.Column('ai_coauthored', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table('consents',
                    sa.Column('id', sa.Uuid(), nullable=False),
                    sa.Column('tenant_id', sa.Uuid(), nullable=False),
                    sa.Column('member_id', sa.Uuid(), nullable=False),
                    sa.Column('scope_item', sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
                    sa.Column('consent_version', sa.Integer(), nullable=False),
                    sa.Column('granted_at', sa.DateTime(timezone=True), nullable=False),
                    sa.Column('withdrawn_at', sa.DateTime(timezone=True), nullable=True),
                    sa.ForeignKeyConstraint(['member_id'], ['members.id'], ),
                    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
                    sa.PrimaryKeyConstraint('id'),
                    sa.UniqueConstraint('member_id', 'scope_item', 'consent_version'),
                    )
    op.create_index(op.f('ix_consents_tenant_id'), 'consents', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_consents_member_id'), 'consents', ['member_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_consents_member_id'), table_name='consents')
    op.drop_index(op.f('ix_consents_tenant_id'), table_name='consents')
    op.drop_table('consents')
    op.drop_column('commits', 'ai_coauthored')
    op.drop_column('pull_requests', 'ai_signal_reason')
    op.drop_column('pull_requests', 'ai_signal')
