"""Append-only, per-tenant audit hash chain."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from sqlalchemy import event, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.config import settings
from app.models import AuditCheckpoint, AuditLog, utcnow

GENESIS = "0" * 64
CHECKPOINT_EVERY = 1_000
PENDING_ANCHORS_KEY = "audit_pending_anchors"
APPEND_ATTEMPTS = 5


class AuditIntegrityError(RuntimeError):
    """Raised when an audit entry cannot be appended safely."""


def _utc_iso(timestamp: datetime) -> str:
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC).isoformat()


def _canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, compact separators, ASCII-escaped.

    The same logical payload must hash identically regardless of key
    insertion order or producer, so request hashes stay verifiable.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def entry_digest(
    *,
    prev_hash: str,
    timestamp: datetime,
    tenant_id: uuid.UUID,
    actor_hash: str,
    action: str,
    resource: str,
    request_hash: str,
) -> str:
    material = "|".join(
        [
            prev_hash,
            _utc_iso(timestamp),
            str(tenant_id),
            actor_hash,
            action,
            resource,
            request_hash,
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class AuditService:
    """Append and verify tenant-scoped audit chains."""

    def __init__(self, secret: str | None = None) -> None:
        self.secret = (secret or settings.audit_hmac_secret).encode("utf-8")

    def actor_hash(self, actor_id: str) -> str:
        return hmac.new(self.secret, actor_id.encode("utf-8"), hashlib.sha256).hexdigest()

    def request_hash(self, payload: Any | None) -> str:
        if payload is None:
            return hashlib.sha256(b"").hexdigest()
        return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()

    def _anchor_file(self, tenant_id: uuid.UUID) -> Path | None:
        """Per-tenant anchor file inside AUDIT_CHECKPOINT_PATH, if configured."""
        raw = settings.audit_checkpoint_path
        if not raw:
            return None
        return Path(raw) / f"{tenant_id}.json"

    def _write_anchor(self, checkpoint: AuditCheckpoint) -> None:
        """Write the external anchor immediately for this checkpoint."""
        self._write_anchor_payload(
            checkpoint.tenant_id,
            {
                "tenant_id": str(checkpoint.tenant_id),
                "checkpoint_id": str(checkpoint.id),
                "upto_entry_id": str(checkpoint.upto_entry_id),
                "hash": checkpoint.hash,
            },
        )

    def _write_anchor_payload(self, tenant_id: uuid.UUID, payload: dict[str, str]) -> None:
        """Atomically write one anchor payload with a unique temp file."""
        path = self._anchor_file(tenant_id)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text(_canonical_json(payload), encoding="utf-8")
            tmp.replace(path)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)

    def _schedule_anchor(self, session: Session, checkpoint: AuditCheckpoint) -> None:
        """Defer the external anchor write until the caller commits.

        Writing at flush time left an orphan anchor when the caller later
        rolled back. Pending payloads are flushed on ``after_commit`` and
        dropped on rollback.
        """
        pending = session.info.setdefault(PENDING_ANCHORS_KEY, [])
        pending.append(
            (
                checkpoint.tenant_id,
                {
                    "tenant_id": str(checkpoint.tenant_id),
                    "checkpoint_id": str(checkpoint.id),
                    "upto_entry_id": str(checkpoint.upto_entry_id),
                    "hash": checkpoint.hash,
                },
            )
        )

    def _acquire_tenant_write_lock(self, session: Session, tenant_id: uuid.UUID) -> None:
        """Serialize same-tenant appends on PostgreSQL.

        A transaction-scoped advisory lock is released automatically on
        commit/rollback, so different tenants still write in parallel.
        SQLite is single-writer at the database level; no extra lock is
        needed there.
        """
        bind = session.get_bind()
        if bind.dialect.name != "postgresql":
            return
        key = int.from_bytes(tenant_id.bytes[:8], "big", signed=True)
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})

    def _ensure_outer_transaction(self, session: Session) -> None:
        """Make sure a SAVEPOINT is nested inside a real transaction.

        Python's sqlite3 driver in legacy transaction mode does not emit
        ``BEGIN`` for SELECT statements, so a SAVEPOINT issued before the
        first DML would sit at the top level and its RELEASE would commit.
        PostgreSQL already has a transaction here.
        """
        bind = session.get_bind()
        if bind.dialect.name != "sqlite":
            return
        connection = session.connection()
        raw = connection.connection.dbapi_connection
        if raw is not None and not getattr(raw, "in_transaction", True):
            connection.exec_driver_sql("BEGIN")

    def _tip(self, session: Session, tenant_id: uuid.UUID) -> AuditLog | None:
        return session.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(cast(Any, AuditLog.seq).desc())
        ).first()

    def append(
        self,
        session: Session,
        *,
        tenant_id: uuid.UUID,
        actor_id: str,
        action: str,
        resource: str,
        request_payload: Any | None = None,
    ) -> AuditLog:
        actor_hash = self.actor_hash(actor_id)
        request_hash = self.request_hash(request_payload)
        last_error: IntegrityError | None = None
        for _attempt in range(APPEND_ATTEMPTS):
            # Serialize same-tenant writers before reading the tip; on
            # PostgreSQL this advisory lock is held until commit/rollback.
            self._acquire_tenant_write_lock(session, tenant_id)
            last = self._tip(session, tenant_id)
            seq = last.seq + 1 if last is not None else 1
            prev_hash = last.entry_hash if last is not None else GENESIS
            timestamp = utcnow()
            digest = entry_digest(
                prev_hash=prev_hash,
                timestamp=timestamp,
                tenant_id=tenant_id,
                actor_hash=actor_hash,
                action=action,
                resource=resource,
                request_hash=request_hash,
            )
            entry = AuditLog(
                tenant_id=tenant_id,
                seq=seq,
                actor_hash=actor_hash,
                action=action,
                resource=resource,
                request_hash=request_hash,
                prev_hash=prev_hash,
                entry_hash=digest,
                created_at=timestamp,
            )
            try:
                # Savepoint scope: a collision rolls back only the new row,
                # never unrelated work already flushed in the caller's txn.
                self._ensure_outer_transaction(session)
                with session.begin_nested():
                    session.add(entry)
                    session.flush()
            except IntegrityError as exc:
                last_error = exc
                if entry in session:
                    session.expunge(entry)
                continue

            if seq == 1 or seq % CHECKPOINT_EVERY == 0:
                self.create_checkpoint(session, tenant_id=tenant_id)
            return entry

        raise AuditIntegrityError("audit chain append conflicted") from last_error

    def create_checkpoint(self, session: Session, *, tenant_id: uuid.UUID) -> AuditCheckpoint:
        latest = self._tip(session, tenant_id)
        if latest is None:
            raise AuditIntegrityError("cannot checkpoint an empty audit chain")
        existing = session.exec(
            select(AuditCheckpoint).where(
                AuditCheckpoint.tenant_id == tenant_id,
                AuditCheckpoint.upto_entry_id == latest.id,
            )
        ).first()
        if existing:
            return existing
        checkpoint = AuditCheckpoint(
            tenant_id=tenant_id,
            upto_entry_id=latest.id,
            hash=latest.entry_hash,
        )
        session.add(checkpoint)
        session.flush()
        self._schedule_anchor(session, checkpoint)
        return checkpoint

    def _verify_anchor(
        self, tenant_id: uuid.UUID, latest_checkpoint: AuditCheckpoint
    ) -> str | None:
        """Compare the DB checkpoint with the external anchor file.

        Returns None when anchoring is not configured or matches;
        otherwise a failure reason. A missing/unreadable anchor fails
        verification when checkpoints exist: silently ignoring a deleted
        anchor would defeat the tamper evidence it exists to provide.
        """
        path = self._anchor_file(tenant_id)
        if path is None:
            return None
        if not path.exists():
            return "checkpoint anchor missing"
        try:
            anchor = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return "checkpoint anchor unreadable"
        if (
            anchor.get("tenant_id") != str(tenant_id)
            or anchor.get("checkpoint_id") != str(latest_checkpoint.id)
            or anchor.get("upto_entry_id") != str(latest_checkpoint.upto_entry_id)
            or anchor.get("hash") != latest_checkpoint.hash
        ):
            return "checkpoint anchor mismatch"
        return None

    def verify(
        self,
        session: Session,
        *,
        tenant_id: uuid.UUID,
        check_anchor: bool = True,
    ) -> dict[str, Any]:
        entries = session.exec(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(cast(Any, AuditLog.seq))
        ).all()
        checkpoints = session.exec(
            select(AuditCheckpoint)
            .where(AuditCheckpoint.tenant_id == tenant_id)
            .order_by(
                cast(Any, AuditCheckpoint.created_at).desc(),
                cast(Any, AuditCheckpoint.id).desc(),
            )
        ).all()

        if not entries:
            return {
                "valid": True,
                "checked_entries": 0,
                "checkpoint_id": None,
                "reason": "empty chain",
            }

        if not checkpoints:
            return {
                "valid": "unknown",
                "checked_entries": 0,
                "checkpoint_id": None,
                "reason": "no checkpoint available",
            }

        entries_by_id = {entry.id: entry for entry in entries}

        def _checkpoint_rank(checkpoint: AuditCheckpoint) -> tuple[int, str, str]:
            pointed = entries_by_id.get(checkpoint.upto_entry_id)
            # A checkpoint pointing at a missing entry must be checked
            # (and reported), so rank it above any existing entry.
            seq_rank = (2**63 - 1) if pointed is None else pointed.seq
            return (
                seq_rank,
                _utc_iso(checkpoint.created_at),
                str(checkpoint.id),
            )

        latest_checkpoint = max(checkpoints, key=_checkpoint_rank)
        checkpoint_entry = session.get(AuditLog, latest_checkpoint.upto_entry_id)
        if checkpoint_entry is None:
            return {
                "valid": False,
                "checked_entries": 0,
                "checkpoint_id": str(latest_checkpoint.id),
                "reason": "checkpoint entry is missing",
            }
        if checkpoint_entry.tenant_id != tenant_id:
            return {
                "valid": False,
                "checked_entries": 0,
                "checkpoint_id": str(latest_checkpoint.id),
                "reason": "checkpoint entry tenant mismatch",
            }
        if checkpoint_entry.entry_hash != latest_checkpoint.hash:
            return {
                "valid": False,
                "checked_entries": 0,
                "checkpoint_id": str(latest_checkpoint.id),
                "reason": "checkpoint hash mismatch",
            }

        prev_hash = GENESIS
        for expected_seq, entry in enumerate(entries, start=1):
            if entry.prev_hash != prev_hash:
                return {
                    "valid": False,
                    "checked_entries": 0,
                    "checkpoint_id": str(latest_checkpoint.id),
                    "reason": "prev_hash mismatch",
                }
            if entry.seq != expected_seq:
                return {
                    "valid": False,
                    "checked_entries": 0,
                    "checkpoint_id": str(latest_checkpoint.id),
                    "reason": "seq mismatch",
                }
            expected = entry_digest(
                prev_hash=entry.prev_hash,
                timestamp=entry.created_at,
                tenant_id=entry.tenant_id,
                actor_hash=entry.actor_hash,
                action=entry.action,
                resource=entry.resource,
                request_hash=entry.request_hash,
            )
            if entry.entry_hash != expected:
                return {
                    "valid": False,
                    "checked_entries": 0,
                    "checkpoint_id": str(latest_checkpoint.id),
                    "reason": "entry hash mismatch",
                }
            prev_hash = entry.entry_hash

        if check_anchor:
            anchor_reason = self._verify_anchor(tenant_id, latest_checkpoint)
            if anchor_reason is not None:
                return {
                    "valid": False,
                    "checked_entries": 0,
                    "checkpoint_id": str(latest_checkpoint.id),
                    "reason": anchor_reason,
                }
            anchor_state = "verified" if self._anchor_file(tenant_id) else "not_configured"
        else:
            anchor_state = "skipped"

        return {
            "valid": True,
            "checked_entries": len(entries),
            "checkpoint_id": str(latest_checkpoint.id),
            "reason": "chain and checkpoint verified",
            "anchor": anchor_state,
        }

    def backfill_missing_anchor(
        self,
        session: Session,
        *,
        tenant_id: uuid.UUID,
        actor_id: str = "operator:audit-anchor-backfill",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Write a missing external checkpoint anchor after verifying the DB chain.

        Operator-only one-time repair for workspaces that already had checkpoints
        before ``AUDIT_CHECKPOINT_PATH`` was enabled (or after volume loss).
        Never overwrites an existing anchor file and never writes an anchor when
        chain verification fails. Records ``audit.anchor_backfilled`` in the
        same transaction so the anchor and audit trail commit atomically.
        """
        path = self._anchor_file(tenant_id)
        if path is None:
            raise AuditIntegrityError("AUDIT_CHECKPOINT_PATH is not configured")

        self._acquire_tenant_write_lock(session, tenant_id)
        if path.exists():
            return {
                "tenant_id": str(tenant_id),
                "status": "skipped_anchor_exists",
                "checkpoint_id": None,
                "anchor_path": str(path),
            }

        verdict = self.verify(session, tenant_id=tenant_id, check_anchor=False)
        if verdict["reason"] == "empty chain":
            return {
                "tenant_id": str(tenant_id),
                "status": "skipped_empty",
                "checkpoint_id": None,
                "anchor_path": str(path),
            }
        if verdict["valid"] is not True or verdict["checkpoint_id"] is None:
            return {
                "tenant_id": str(tenant_id),
                "status": "failed_verification",
                "reason": verdict["reason"],
                "checkpoint_id": verdict["checkpoint_id"],
                "anchor_path": str(path),
            }

        checkpoint = session.get(AuditCheckpoint, uuid.UUID(str(verdict["checkpoint_id"])))
        if checkpoint is None or checkpoint.tenant_id != tenant_id:
            return {
                "tenant_id": str(tenant_id),
                "status": "failed_verification",
                "reason": "checkpoint record missing",
                "checkpoint_id": verdict["checkpoint_id"],
                "anchor_path": str(path),
            }

        if dry_run:
            return {
                "tenant_id": str(tenant_id),
                "status": "would_backfill",
                "checkpoint_id": str(checkpoint.id),
                "checked_entries": verdict["checked_entries"],
                "anchor_path": str(path),
            }

        # Schedule the verified checkpoint anchor first; if appending the audit
        # entry crosses CHECKPOINT_EVERY, append() schedules the newer checkpoint
        # after it so after_commit publishes the latest checkpoint last.
        self._schedule_anchor(session, checkpoint)
        self.append(
            session,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action="audit.anchor_backfilled",
            resource=f"checkpoint:{checkpoint.id}",
            request_payload={
                "checkpoint_id": str(checkpoint.id),
                "upto_entry_id": str(checkpoint.upto_entry_id),
                "checked_entries": verdict["checked_entries"],
            },
        )
        return {
            "tenant_id": str(tenant_id),
            "status": "backfilled",
            "checkpoint_id": str(checkpoint.id),
            "checked_entries": verdict["checked_entries"],
            "anchor_path": str(path),
        }


@event.listens_for(AuditLog, "before_update")
def _block_audit_update(*_: Any) -> None:
    raise AuditIntegrityError("audit entries are append-only")


@event.listens_for(AuditLog, "before_delete")
def _block_audit_delete(*_: Any) -> None:
    raise AuditIntegrityError("audit entries are append-only")


@event.listens_for(Session, "after_commit")
def _flush_pending_audit_anchors(session: Session) -> None:
    # SAVEPOINT release also fires after_commit; only the outer transaction
    # commit should publish anchors.
    if session.get_nested_transaction() is not None:
        return
    pending = session.info.pop(PENDING_ANCHORS_KEY, None)
    if not pending:
        return
    service = AuditService()
    for tenant_id, payload in pending:
        service._write_anchor_payload(tenant_id, payload)


@event.listens_for(Session, "after_rollback")
def _drop_pending_audit_anchors(session: Session) -> None:
    # A rolled-back savepoint must not discard anchors scheduled by earlier
    # work in the still-open outer transaction.
    if session.get_nested_transaction() is not None:
        return
    session.info.pop(PENDING_ANCHORS_KEY, None)
