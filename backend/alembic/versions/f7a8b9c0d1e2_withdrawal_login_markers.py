"""Add withdrawal_login_markers table for tenant-scoped HMAC login enforcement.

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-21
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f7a8b9c0d1e2"
down_revision: str | Sequence[str] | None = "e6f7a8b9c0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_unique_object(
    inspector: sa.Inspector, table_name: str, name: str
) -> bool:
    """Return True if a unique constraint or index with ``name`` exists."""
    constraints = inspector.get_unique_constraints(table_name)
    if any(item.get("name") == name for item in constraints):
        return True
    indexes = inspector.get_indexes(table_name)
    return any(item.get("name") == name for item in indexes)


def _assert_compatible_schema(bind: sa.Connection) -> None:
    """Fail before any DDL write if an incompatible draft schema is present."""
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "withdrawal_login_markers" in tables:
        raise RuntimeError(
            "Incompatible schema detected before creating withdrawal_login_markers: "
            "table 'withdrawal_login_markers' already exists (possible draft revision "
            "sharing e6f7a8b9c0d1)."
        )
    missing_tables = sorted({"audit_logs", "members", "consents"} - tables)
    if missing_tables:
        raise RuntimeError(
            "Incompatible schema detected before creating withdrawal_login_markers: "
            f"missing required table(s): {', '.join(missing_tables)}."
        )
    audit_cols = {col["name"] for col in inspector.get_columns("audit_logs")}
    if "seq" not in audit_cols:
        raise RuntimeError(
            "Incompatible schema detected before creating withdrawal_login_markers: "
            "audit_logs.seq is missing (expected merged revision e6f7a8b9c0d1)."
        )
    consent_cols = {col["name"] for col in inspector.get_columns("consents")}
    missing = sorted({"purged_at", "legacy_unreconciled"} - consent_cols)
    if missing:
        raise RuntimeError(
            "Incompatible schema detected before creating withdrawal_login_markers: "
            f"consents missing required column(s): {', '.join(missing)}."
        )
    if _has_unique_object(inspector, "members", "uq_members_tenant_id"):
        raise RuntimeError(
            "Incompatible schema detected before creating withdrawal_login_markers: "
            "uq_members_tenant_id already exists on members."
        )
    if _has_unique_object(
        inspector, "consents", "uq_consents_tenant_id_member_scope"
    ):
        raise RuntimeError(
            "Incompatible schema detected before creating withdrawal_login_markers: "
            "uq_consents_tenant_id_member_scope already exists on consents."
        )


def upgrade() -> None:
    bind = op.get_bind()
    if not op.get_context().as_sql:
        _assert_compatible_schema(bind)

    dialect = bind.dialect.name
    if dialect == "sqlite":
        op.create_index(
            "uq_members_tenant_id",
            "members",
            ["tenant_id", "id"],
            unique=True,
        )
        op.create_index(
            "uq_consents_tenant_id_member_scope",
            "consents",
            ["tenant_id", "id", "member_id", "scope_item"],
            unique=True,
        )
    else:
        op.create_unique_constraint(
            "uq_members_tenant_id",
            "members",
            ["tenant_id", "id"],
        )
        op.create_unique_constraint(
            "uq_consents_tenant_id_member_scope",
            "consents",
            ["tenant_id", "id", "member_id", "scope_item"],
        )

    check_constraints: list[sa.CheckConstraint] = [
        sa.CheckConstraint(
            "(source_consent_id IS NULL AND source_consent_scope IS NULL) OR "
            "(source_consent_id IS NOT NULL AND source_consent_scope IS NOT NULL "
            "AND source_consent_scope = 'ingestion')",
            name="ck_wlm_source_consent_tuple",
        )
    ]
    if dialect == "sqlite":
        check_constraints.extend(
            [
                sa.CheckConstraint(
                    "length(key_id) BETWEEN 1 AND 32 "
                    "AND key_id NOT GLOB '*[^A-Za-z0-9._-]*'",
                    name="ck_wlm_key_id_format",
                ),
                sa.CheckConstraint(
                    "length(login_hmac) = 64 AND login_hmac NOT GLOB '*[^0-9a-f]*'",
                    name="ck_wlm_login_hmac_hex",
                ),
                sa.CheckConstraint(
                    "length(key_fingerprint) = 64 "
                    "AND key_fingerprint NOT GLOB '*[^0-9a-f]*'",
                    name="ck_wlm_key_fingerprint_hex",
                ),
            ]
        )
    else:
        check_constraints.extend(
            [
                sa.CheckConstraint(
                    "key_id ~ '^[A-Za-z0-9._-]{1,32}$'",
                    name="ck_wlm_key_id_format",
                ),
                sa.CheckConstraint(
                    "login_hmac ~ '^[0-9a-f]{64}$'",
                    name="ck_wlm_login_hmac_hex",
                ),
                sa.CheckConstraint(
                    "key_fingerprint ~ '^[0-9a-f]{64}$'",
                    name="ck_wlm_key_fingerprint_hex",
                ),
            ]
        )

    op.create_table(
        "withdrawal_login_markers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("source_consent_id", sa.Uuid(), nullable=True),
        sa.Column("source_consent_scope", sa.String(length=32), nullable=True),
        sa.Column("key_id", sa.String(length=32), nullable=False),
        sa.Column("key_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("login_hmac", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id", "member_id"],
            ["members.tenant_id", "members.id"],
            name="fk_wlm_tenant_member",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_consent_id", "member_id", "source_consent_scope"],
            [
                "consents.tenant_id",
                "consents.id",
                "consents.member_id",
                "consents.scope_item",
            ],
            name="fk_wlm_tenant_consent_member_scope",
        ),
        *check_constraints,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_withdrawal_login_markers_tenant_id",
        "withdrawal_login_markers",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_withdrawal_login_markers_member_id",
        "withdrawal_login_markers",
        ["member_id"],
        unique=False,
    )
    op.create_index(
        "ix_withdrawal_login_markers_source_consent_id",
        "withdrawal_login_markers",
        ["source_consent_id"],
        unique=False,
    )
    op.create_index(
        "uq_wlm_with_consent",
        "withdrawal_login_markers",
        ["tenant_id", "member_id", "source_consent_id", "key_id", "login_hmac"],
        unique=True,
        sqlite_where=sa.text("source_consent_id IS NOT NULL"),
        postgresql_where=sa.text("source_consent_id IS NOT NULL"),
    )
    op.create_index(
        "uq_wlm_no_consent",
        "withdrawal_login_markers",
        ["tenant_id", "member_id", "key_id", "login_hmac"],
        unique=True,
        sqlite_where=sa.text("source_consent_id IS NULL"),
        postgresql_where=sa.text("source_consent_id IS NULL"),
    )
    op.create_index(
        "ix_wlm_tenant_active_lookup",
        "withdrawal_login_markers",
        ["tenant_id", "key_id", "login_hmac"],
        unique=False,
        sqlite_where=sa.text("retired_at IS NULL"),
        postgresql_where=sa.text("retired_at IS NULL"),
    )
    op.create_index(
        "ix_wlm_tenant_member_active",
        "withdrawal_login_markers",
        ["tenant_id", "member_id"],
        unique=False,
        sqlite_where=sa.text("retired_at IS NULL"),
        postgresql_where=sa.text("retired_at IS NULL"),
    )


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError(
            "Offline downgrade (--sql) of withdrawal_login_markers is unsupported "
            "because row counts cannot be checked before emitting destructive DDL. "
            "Run downgrade online against the target database; if the table is "
            "non-empty, back up its rows and set ALLOW_LOSSY_MARKER_DOWNGRADE=1."
        )
    count = op.get_bind().execute(
        sa.text("SELECT count(*) FROM withdrawal_login_markers")
    ).scalar()
    if count and os.getenv("ALLOW_LOSSY_MARKER_DOWNGRADE") != "1":
        raise RuntimeError(
            "Refusing lossy downgrade of withdrawal_login_markers with "
            f"{count} row(s); set ALLOW_LOSSY_MARKER_DOWNGRADE=1 after backup."
        )
    op.drop_index("ix_wlm_tenant_member_active", table_name="withdrawal_login_markers")
    op.drop_index("ix_wlm_tenant_active_lookup", table_name="withdrawal_login_markers")
    op.drop_index("uq_wlm_no_consent", table_name="withdrawal_login_markers")
    op.drop_index("uq_wlm_with_consent", table_name="withdrawal_login_markers")
    op.drop_index(
        "ix_withdrawal_login_markers_source_consent_id",
        table_name="withdrawal_login_markers",
    )
    op.drop_index(
        "ix_withdrawal_login_markers_member_id",
        table_name="withdrawal_login_markers",
    )
    op.drop_index(
        "ix_withdrawal_login_markers_tenant_id",
        table_name="withdrawal_login_markers",
    )
    op.drop_table("withdrawal_login_markers")
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.drop_index("uq_consents_tenant_id_member_scope", table_name="consents")
        op.drop_index("uq_members_tenant_id", table_name="members")
    else:
        op.drop_constraint(
            "uq_consents_tenant_id_member_scope", "consents", type_="unique"
        )
        op.drop_constraint("uq_members_tenant_id", "members", type_="unique")
