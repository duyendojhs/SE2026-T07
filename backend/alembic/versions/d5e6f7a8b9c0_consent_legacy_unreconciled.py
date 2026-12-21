"""track unresolved legacy withdrawals per consent (issue #177)

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-12-20

Option B durable legacy classification:
- Adds ``consents.legacy_unreconciled BOOLEAN NOT NULL DEFAULT FALSE``.
- Conservatively marks EVERY pre-existing row with
  ``scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL``
  as ``legacy_unreconciled = TRUE`` (never infers completion from sibling rows,
  ``Member.active``, timestamps, audit ordering, or missing data).
- Preserves existing ``purged_at IS NOT NULL`` rows, active grants, and
  unrelated consent scopes as ``FALSE``.
- Enforces valid state combinations via CHECK constraint
  ``ck_consents_legacy_unreconciled_state`` (non-SQLite; SQLModel metadata and
  service-layer ``_load_ingestion_history`` enforce on all dialects).
- Updates partial index ``ix_consents_pending_ingestion_purge`` to exclude
  ``legacy_unreconciled`` rows from the automated sweep queue.
- Refuses online downgrade if any row remains ``legacy_unreconciled = TRUE``
  unless ``ALLOW_LOSSY_CONSENT_DOWNGRADE=1`` is explicitly set after backup.
"""
import os
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd5e6f7a8b9c0'
down_revision: str | Sequence[str] | None = 'c4d5e6f7a8b9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PENDING_PURGE_INDEX = 'ix_consents_pending_ingestion_purge'
OLD_PENDING_PURGE_WHERE = (
    "scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL"
)
NEW_PENDING_PURGE_WHERE = (
    "scope_item = 'ingestion' AND withdrawn_at IS NOT NULL "
    "AND purged_at IS NULL AND NOT legacy_unreconciled"
)
LEGACY_CHECK = 'ck_consents_legacy_unreconciled_state'
LEGACY_CHECK_EXPR = (
    "NOT legacy_unreconciled OR "
    "(scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL)"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'consents',
        sa.Column(
            'legacy_unreconciled',
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    consents_t = sa.table(
        'consents',
        sa.column('scope_item', sa.String),
        sa.column('withdrawn_at', sa.DateTime(timezone=True)),
        sa.column('purged_at', sa.DateTime(timezone=True)),
        sa.column('legacy_unreconciled', sa.Boolean),
    )
    op.execute(
        consents_t.update()
        .where(
            consents_t.c.scope_item == 'ingestion',
            consents_t.c.withdrawn_at.is_not(None),
            consents_t.c.purged_at.is_(None),
        )
        .values(legacy_unreconciled=sa.true())
    )
    if op.get_bind().dialect.name != 'sqlite':
        op.create_check_constraint(LEGACY_CHECK, 'consents', LEGACY_CHECK_EXPR)
    op.drop_index(PENDING_PURGE_INDEX, table_name='consents')
    op.create_index(
        PENDING_PURGE_INDEX,
        'consents',
        ['tenant_id', 'member_id'],
        unique=False,
        postgresql_where=sa.text(NEW_PENDING_PURGE_WHERE),
        sqlite_where=sa.text(NEW_PENDING_PURGE_WHERE),
    )


def downgrade() -> None:
    """Downgrade schema."""
    if not op.get_context().as_sql:
        bind = op.get_bind()
        consents_t = sa.table('consents', sa.column('legacy_unreconciled', sa.Boolean))
        legacy_count = bind.execute(
            sa.select(sa.func.count())
            .select_from(consents_t)
            .where(consents_t.c.legacy_unreconciled.is_(True))
        ).scalar_one()
        if (
            legacy_count > 0
            and os.environ.get('ALLOW_LOSSY_CONSENT_DOWNGRADE') != '1'
        ):
            raise RuntimeError(
                f'Refusing to downgrade consents.legacy_unreconciled: {legacy_count} '
                'row(s) remain marked unreconciled. Dropping this column discards '
                'per-row legacy reconciliation state and risks misclassifying or '
                're-evaluating unresolved withdrawals. Reconcile or back up/export '
                'them first, or set ALLOW_LOSSY_CONSENT_DOWNGRADE=1 to override.'
            )
    op.drop_index(PENDING_PURGE_INDEX, table_name='consents')
    if op.get_bind().dialect.name != 'sqlite':
        op.drop_constraint(LEGACY_CHECK, 'consents', type_='check')
    op.drop_column('consents', 'legacy_unreconciled')
    op.create_index(
        PENDING_PURGE_INDEX,
        'consents',
        ['tenant_id', 'member_id'],
        unique=False,
        postgresql_where=sa.text(OLD_PENDING_PURGE_WHERE),
        sqlite_where=sa.text(OLD_PENDING_PURGE_WHERE),
    )
