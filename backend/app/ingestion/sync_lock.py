"""Atomic tenant/repository sync ownership acquisition and fencing (#347).

Guarantees at most one live backfill owner per repository across independent
database sessions:
- Acquisition is a single conditional SQL UPDATE that atomically sets
  `sync_status='syncing'`, `sync_started_at`, `sync_heartbeat_at`, and a fresh
  `sync_owner_token`.
- Live runs periodically renew `sync_heartbeat_at` fenced by `sync_owner_token`
  inside the same transaction as each chunk commit; if ownership was superseded
  (`rowcount != 1`), the chunk rolls back and `SyncOwnershipLostError` aborts
  the superseded run before it can write ingested data or terminal state.
- Ownership stays active throughout `execute_rules` and is released atomically
  in `complete_sync_ownership` fenced by `sync_owner_token`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import and_, or_, update
from sqlmodel import Session, col

from app.models import Repository, utcnow


class SyncOwnershipLostError(RuntimeError):
    """Raised when a running sync detects its fencing token was superseded."""


def _utc(value: datetime | None) -> datetime:
    current = value or utcnow()
    if current.tzinfo is None:
        return current.replace(tzinfo=UTC)
    return current.astimezone(UTC)


def _stale_predicate(cutoff: datetime) -> Any:
    hb = col(Repository.sync_heartbeat_at)
    started = col(Repository.sync_started_at)
    return or_(
        and_(hb.is_(None), or_(started.is_(None), started < cutoff)),
        and_(hb.is_not(None), hb < cutoff),
    )


def _rowcount(session: Session, stmt: Any) -> int:
    result = cast(Any, session.execute(stmt, execution_options={"synchronize_session": False}))
    return int(result.rowcount or 0)


def try_acquire_sync_ownership(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    stale_timeout_seconds: int,
    now: datetime | None = None,
) -> uuid.UUID | None:
    """Atomically acquire exclusive sync ownership for `(tenant_id, repo_id)`.

    Returns a fresh fencing `UUID` when acquired, or `None` if an active owner
    holds a non-stale lock. Commits on success so other sessions immediately
    observe the lock before network pagination begins.
    """
    current = _utc(now)
    cutoff = current - timedelta(seconds=max(stale_timeout_seconds, 0))
    token = uuid.uuid4()
    stmt = (
        update(Repository)
        .where(
            col(Repository.id) == repo_id,
            col(Repository.tenant_id) == tenant_id,
            or_(
                col(Repository.sync_status) != "syncing",
                _stale_predicate(cutoff),
            ),
        )
        .values(
            sync_status="syncing",
            sync_started_at=current,
            sync_heartbeat_at=current,
            sync_owner_token=token,
            sync_error=None,
        )
    )
    if _rowcount(session, stmt) != 1:
        session.rollback()
        return None
    session.commit()
    return token


def recover_stale_sync_if_needed(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    stale_timeout_seconds: int,
    now: datetime | None = None,
) -> bool:
    """Atomically reset an abandoned stale `syncing` row to `error`."""
    current = _utc(now)
    cutoff = current - timedelta(seconds=max(stale_timeout_seconds, 0))
    stmt = (
        update(Repository)
        .where(
            col(Repository.id) == repo_id,
            col(Repository.tenant_id) == tenant_id,
            col(Repository.sync_status) == "syncing",
            _stale_predicate(cutoff),
        )
        .values(
            sync_status="error",
            sync_started_at=None,
            sync_heartbeat_at=None,
            sync_owner_token=None,
            sync_error="stale sync recovered",
        )
    )
    if _rowcount(session, stmt) == 1:
        session.commit()
        return True
    session.rollback()
    return False


def renew_sync_heartbeat(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    owner_token: uuid.UUID,
    now: datetime | None = None,
    last_synced_at: datetime | None = None,
) -> None:
    """Verify fencing ownership and refresh `sync_heartbeat_at` in the current tx.

    Does not commit so callers can combine the fencing check atomically with
    chunk writes. Rolls back and raises `SyncOwnershipLostError` if superseded.
    """
    current = _utc(now)
    values: dict[str, Any] = {"sync_heartbeat_at": current}
    if last_synced_at is not None:
        values["last_synced_at"] = _utc(last_synced_at)
    stmt = (
        update(Repository)
        .where(
            col(Repository.id) == repo_id,
            col(Repository.tenant_id) == tenant_id,
            col(Repository.sync_owner_token) == owner_token,
        )
        .values(**values)
    )
    if _rowcount(session, stmt) != 1:
        session.rollback()
        raise SyncOwnershipLostError("sync ownership lost to a newer run")


def complete_sync_ownership(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    owner_token: uuid.UUID,
    status: str,
    sync_error: str | None,
    last_synced_at: datetime | None = None,
) -> None:
    """Atomically persist terminal sync status and release ownership iff fenced."""
    values: dict[str, Any] = {
        "sync_status": status,
        "sync_error": sync_error,
        "sync_started_at": None,
        "sync_heartbeat_at": None,
        "sync_owner_token": None,
    }
    if last_synced_at is not None:
        values["last_synced_at"] = _utc(last_synced_at)
    stmt = (
        update(Repository)
        .where(
            col(Repository.id) == repo_id,
            col(Repository.tenant_id) == tenant_id,
            col(Repository.sync_owner_token) == owner_token,
        )
        .values(**values)
    )
    if _rowcount(session, stmt) != 1:
        session.rollback()
        raise SyncOwnershipLostError("sync ownership lost before terminal write")
    session.commit()
