"""track purge completion per consent withdrawal (issue #177)

Revision ID: c4d5e6f7a8b9
Revises: a3b4c5d6e7f8
Create Date: 2026-12-19

Schema-only migration:
- Adds nullable ``consents.purged_at`` (TIMESTAMPTZ, no server default) so
  existing withdrawal rows are never silently marked completed or purged.
- Adds CHECK constraint ``ck_consents_purged_requires_withdrawn`` to forbid
  ``purged_at IS NOT NULL`` when ``withdrawn_at IS NULL``.
- Adds partial index ``ix_consents_pending_ingestion_purge`` on
  ``(tenant_id, member_id)`` for pending ingestion withdrawals.
- Refuses downgrade if any row has ``purged_at IS NOT NULL`` unless
  ``ALLOW_LOSSY_CONSENT_DOWNGRADE=1`` is explicitly set after backup.
"""
import os
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c4d5e6f7a8b9'
down_revision: str | Sequence[str] | None = 'a3b4c5d6e7f8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PENDING_PURGE_INDEX = 'ix_consents_pending_ingestion_purge'
PENDING_PURGE_WHERE = (
    "scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL"
)
PURGED_CHECK = 'ck_consents_purged_requires_withdrawn'


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'consents',
        sa.Column('purged_at', sa.DateTime(timezone=True), nullable=True),
    )
    if op.get_bind().dialect.name != 'sqlite':
        op.create_check_constraint(
            PURGED_CHECK,
            'consents',
            'purged_at IS NULL OR withdrawn_at IS NOT NULL',
        )
    op.create_index(
        PENDING_PURGE_INDEX,
        'consents',
        ['tenant_id', 'member_id'],
        unique=False,
        postgresql_where=sa.text(PENDING_PURGE_WHERE),
        sqlite_where=sa.text(PENDING_PURGE_WHERE),
    )


def downgrade() -> None:
    """Downgrade schema."""
    if not op.get_context().as_sql:
        bind = op.get_bind()
        purged_count = bind.execute(
            sa.text('SELECT COUNT(*) FROM consents WHERE purged_at IS NOT NULL')
        ).scalar_one()
        if (
            purged_count > 0
            and os.environ.get('ALLOW_LOSSY_CONSENT_DOWNGRADE') != '1'
        ):
            raise RuntimeError(
                f'Refusing to downgrade consents.purged_at: {purged_count} row(s) '
                'have recorded purge completion timestamps. Dropping this column '
                'discards completion evidence and risks re-evaluating completed '
                'withdrawals on re-upgrade. Back up/export completion evidence first, '
                'or set ALLOW_LOSSY_CONSENT_DOWNGRADE=1 to override.'
            )
    op.drop_index(PENDING_PURGE_INDEX, table_name='consents')
    if op.get_bind().dialect.name != 'sqlite':
        op.drop_constraint(PURGED_CHECK, 'consents', type_='check')
    op.drop_column('consents', 'purged_at')
