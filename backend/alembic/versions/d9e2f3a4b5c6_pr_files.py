"""pr_files table: PR changed-file metadata via GraphQL (issue #61)

Revision ID: d9e2f3a4b5c6
Revises: c8f1d2a3b4e5
Create Date: 2026-12-10

"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd9e2f3a4b5c6'
down_revision: str | Sequence[str] | None = 'c8f1d2a3b4e5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('pr_files',
                    sa.Column('id', sa.Uuid(), nullable=False),
                    sa.Column('tenant_id', sa.Uuid(), nullable=False),
                    sa.Column('repo_id', sa.Uuid(), nullable=False),
                    sa.Column('pr_id', sa.Uuid(), nullable=False),
                    sa.Column('path', sqlmodel.sql.sqltypes.AutoString(length=1024), nullable=False),
                    sa.Column('additions', sa.Integer(), nullable=False),
                    sa.Column('deletions', sa.Integer(), nullable=False),
                    sa.ForeignKeyConstraint(['pr_id'], ['pull_requests.id'], ),
                    sa.ForeignKeyConstraint(['repo_id'], ['repositories.id'], ),
                    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
                    sa.PrimaryKeyConstraint('id'),
                    sa.UniqueConstraint('pr_id', 'path'),
                    )
    op.create_index(op.f('ix_pr_files_tenant_id'), 'pr_files', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_pr_files_repo_id'), 'pr_files', ['repo_id'], unique=False)
    op.create_index(op.f('ix_pr_files_pr_id'), 'pr_files', ['pr_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_pr_files_pr_id'), table_name='pr_files')
    op.drop_index(op.f('ix_pr_files_repo_id'), table_name='pr_files')
    op.drop_index(op.f('ix_pr_files_tenant_id'), table_name='pr_files')
    op.drop_table('pr_files')
