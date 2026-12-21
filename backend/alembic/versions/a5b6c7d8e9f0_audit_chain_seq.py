"""monotonic per-tenant audit chain sequence (#181)

Revision ID: a5b6c7d8e9f0
Revises: f4a5b6c7d8e9
Create Date: 2026-12-21

Adds ``audit_logs.seq`` (per-tenant 1..N) and backfills existing rows by
walking the hash chain from GENESIS -> prev_hash -> entry_hash, so
historical entry hashes, prev_hash links and timestamps are untouched.
This also unbricks tenants whose chain was wedged by inverted ties in
``(created_at, id)`` ordering.
"""
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a5b6c7d8e9f0'
down_revision: str | Sequence[str] | None = 'f4a5b6c7d8e9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GENESIS = "0" * 64


def _backfill_seq(connection: Any) -> None:
    tenant_ids = connection.execute(
        sa.text("SELECT DISTINCT tenant_id FROM audit_logs")
    ).scalars().all()
    for tenant_id in tenant_ids:
        rows = connection.execute(
            sa.text(
                "SELECT id, prev_hash, entry_hash, created_at "
                "FROM audit_logs WHERE tenant_id = :tid"
            ),
            {"tid": tenant_id},
        ).mappings().all()
        by_prev = {row["prev_hash"]: row for row in rows}
        ordered: list[Any] = []
        current_hash = GENESIS
        seen: set[str] = set()
        while current_hash in by_prev:
            row = by_prev.pop(current_hash)
            if row["entry_hash"] in seen:
                break
            seen.add(row["entry_hash"])
            ordered.append(row)
            current_hash = row["entry_hash"]
        # A damaged/cyclic chain still gets deterministic unique seq values;
        # verification will continue to report the break.
        leftover = sorted(
            by_prev.values(), key=lambda r: (str(r["created_at"]), str(r["id"]))
        )
        ordered.extend(leftover)
        for seq, row in enumerate(ordered, start=1):
            connection.execute(
                sa.text(
                    "UPDATE audit_logs SET seq = :seq "
                    "WHERE tenant_id = :tid AND id = :id"
                ),
                {"seq": seq, "tid": tenant_id, "id": row["id"]},
            )


def upgrade() -> None:
    with op.batch_alter_table("audit_logs") as batch:
        batch.add_column(sa.Column("seq", sa.BigInteger(), nullable=True))
    _backfill_seq(op.get_bind())
    with op.batch_alter_table("audit_logs") as batch:
        batch.alter_column(
            "seq", existing_type=sa.BigInteger(), nullable=False
        )
        batch.create_unique_constraint(
            "uq_audit_logs_tenant_seq", ["tenant_id", "seq"]
        )


def downgrade() -> None:
    with op.batch_alter_table("audit_logs") as batch:
        batch.drop_constraint("uq_audit_logs_tenant_seq", type_="unique")
        batch.drop_column("seq")
