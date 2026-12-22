"""ARQ worker: process stored webhook events and evaluate rules.

Run with:  arq app.worker.WorkerSettings
The worker never runs migrations; compose starts it after the backend
service has applied them (same image, overridden command).
"""

from __future__ import annotations

import logging
import uuid
import weakref
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar, cast

from arq.connections import RedisSettings
from arq.cron import cron
from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import aliased
from sqlmodel import Session, select

from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_INGESTION,
    ingestion_purge_eligibility,
    lock_member,
    lock_tenants,
)
from app.core.config import settings
from app.db import engine
from app.ingestion.privacy import (
    WithdrawalMarkerKeyError,
    verify_runtime_marker_key_readiness,
)
from app.ingestion.processor import process_raw_event
from app.ingestion.queue import (
    enqueue_member_purge_status,
    enqueue_tenant_rules,
    is_marker_key_configured,
)
from app.ingestion.retention import execute_member_purge, run_retention
from app.models import Consent, RawEvent, Tenant
from app.rules.runner import execute_rules

RULES_DEBOUNCE_SECONDS = 30
PURGE_RECOVERY_BATCH_SIZE = 50
PURGE_RECOVERY_RETRY_COOLDOWN_SECONDS = 300.0
PURGE_SLA_WARNING_HOURS = 18
PURGE_SLA_BREACH_HOURS = 24
logger = logging.getLogger(__name__)
# Per-engine keyset cursor so blocked actionable rows (cooldown, queued,
# in-progress, or repeating errors) cannot starve newer eligible obligations
# across consecutive sweeps while keeping each sweep strictly bounded.
_purge_recovery_cursors: weakref.WeakKeyDictionary[
    Any, tuple[datetime, uuid.UUID]
] = weakref.WeakKeyDictionary()


async def process_webhook_event(ctx: dict[str, Any], delivery_id: str) -> str:
    """Process one delivery by id. Missing/already-processed events are no-ops."""
    with Session(engine) as session:
        event = session.exec(
            select(RawEvent).where(RawEvent.delivery_id == delivery_id)
        ).first()
        if event is None:
            return "not_found"
        if event.processed_at is not None:
            return "already_processed"
        result = process_raw_event(session, event)
        session.commit()
        tenant_id = event.tenant_id
    # Debounced rule run; when Redis scheduling fails run inline so the
    # findings still converge to the new facts.
    if tenant_id is not None and not await enqueue_tenant_rules(
        str(tenant_id), defer_seconds=RULES_DEBOUNCE_SECONDS
    ):
        with Session(engine) as rules_session:
            execute_rules(rules_session, tenant_id)
    return result


async def evaluate_tenant_rules(ctx: dict[str, Any], tenant_id: str) -> dict[str, Any]:
    """Evaluate and persist rule findings for one tenant."""
    with Session(engine) as session:
        result, error = execute_rules(session, uuid.UUID(tenant_id))
    if error is not None or result is None:
        return {"error": error or "rules evaluation failed"}
    return result.to_dict()


async def run_rules_sweep(ctx: dict[str, Any]) -> int:
    """Hourly sweep: schedule a debounced rule run for every tenant."""
    with Session(engine) as session:
        tenant_ids = list(session.exec(select(Tenant.id)).all())
    processed = 0
    for tenant_id in tenant_ids:
        if not await enqueue_tenant_rules(str(tenant_id), defer_seconds=0):
            with Session(engine) as rules_session:
                execute_rules(rules_session, tenant_id)
        processed += 1
    return processed


async def purge_member_job(
    ctx: dict[str, Any],
    tenant_id: str,
    member_id: str,
    withdrawn_consent_id: str | None = None,
) -> dict[str, Any]:
    """Withdrawal purge for one member (ADR-013 scope a, #145, #177).

    ``withdrawn_consent_id`` defaults to ``None`` for compatibility with
    already-queued 2-arg jobs; both forms enforce ``require_withdrawn_ingestion``
    so a stale purge never revokes an active re-grant.
    """
    expected_id: uuid.UUID | None = None
    if withdrawn_consent_id is not None:
        try:
            expected_id = uuid.UUID(withdrawn_consent_id)
        except ValueError:
            return {
                "status": "skipped_stale",
                "pulse_deleted": 0,
                "logins_anonymized": 0,
                "consents_withdrawn": 0,
            }
    with Session(engine) as session:
        try:
            status, counts = execute_member_purge(
                session,
                tenant_id=uuid.UUID(tenant_id),
                member_id=uuid.UUID(member_id),
                expected_withdrawn_consent_id=expected_id,
                require_withdrawn_ingestion=True,
                allow_multiple_pending=False,
            )
        except ValueError:
            return {"status": "not_found"}
    return {"status": status, **counts}


def resolve_terminal_purge_status(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    consent_id: uuid.UUID,
) -> str:
    """Re-read DB state when ARQ reports a completed terminal result.

    Never claims ``scheduled`` or ``completed`` without durable DB confirmation.
    """
    row = session.exec(
        select(Consent)
        .where(
            Consent.id == consent_id,
            Consent.tenant_id == tenant_id,
            Consent.member_id == member_id,
        )
        .execution_options(populate_existing=True)
    ).first()
    if row is not None and row.purged_at is not None:
        return "already_purged"
    active_grant = session.exec(
        select(Consent.id)
        .where(
            Consent.tenant_id == tenant_id,
            Consent.member_id == member_id,
            Consent.scope_item == "ingestion",
            Consent.consent_version == CONSENT_VERSION,
            Consent.withdrawn_at == None,
        )
        .execution_options(populate_existing=True)
    ).first()
    if active_grant is not None:
        return "skipped_regranted"
    if row is not None and row.legacy_unreconciled:
        return "skipped_ambiguous_legacy"
    return "pending_unavailable"


async def recover_pending_member_purge(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    withdrawn_consent_id: uuid.UUID,
    min_failed_age_seconds: float = 0.0,
) -> str:
    """Internal recovery for one exact pending ingestion withdrawal obligation.

    Re-checks eligibility under tenant+member locks without ever calling
    ``withdraw_consent`` or touching active re-grants. Binds queue inspection
    and atomic failed-job recovery to ``(tenant_id, member_id, consent_id)``.
    """
    try:
        lock_tenants(session, [tenant_id])
        member = lock_member(session, tenant_id, member_id)
        if member is None:
            session.rollback()
            return "not_found"
        eligibility = ingestion_purge_eligibility(
            session,
            tenant_id,
            member_id,
            expected_withdrawn_consent_id=withdrawn_consent_id,
            allow_multiple_pending=False,
            skip_ambiguous_legacy=True,
            version=CONSENT_VERSION,
        )
    finally:
        session.rollback()

    if eligibility == "regranted":
        return "skipped_regranted"
    if eligibility == "already_purged":
        return "already_purged"
    if eligibility == "ambiguous_legacy":
        return "skipped_ambiguous_legacy"
    if eligibility == "ambiguous":
        return "skipped_ambiguous"
    if eligibility != "withdrawn":
        return "skipped_stale"

    q_status = await enqueue_member_purge_status(
        str(tenant_id),
        str(member_id),
        str(withdrawn_consent_id),
        allow_failed_recovery=is_marker_key_configured(),
        min_failed_age_seconds=min_failed_age_seconds,
    )
    if q_status in ("enqueued", "already_queued", "already_in_progress"):
        return q_status
    if q_status == "terminal_complete":
        return resolve_terminal_purge_status(
            session,
            tenant_id=tenant_id,
            member_id=member_id,
            consent_id=withdrawn_consent_id,
        )
    if q_status == "terminal_failed":
        return "pending_unavailable"

    try:
        purge_status, _counts = execute_member_purge(
            session,
            tenant_id=tenant_id,
            member_id=member_id,
            expected_withdrawn_consent_id=withdrawn_consent_id,
            require_withdrawn_ingestion=True,
            allow_multiple_pending=False,
        )
    except WithdrawalMarkerKeyError:
        return "pending_unavailable"
    return (
        "completed"
        if purge_status == "purged"
        else "already_purged"
        if purge_status == "skipped_already_purged"
        else purge_status
    )


def _actionable_pending_purge_filters() -> tuple[Any, ...]:
    """Predicates for ordinary pending ingestion withdrawals not superseded by a re-grant.

    Evaluated in SQL before ``COUNT(*)`` and ``LIMIT`` so superseded rows
    neither starve newer pending obligations nor inflate 18h/24h SLA alerts.
    Transactional eligibility is still re-checked under tenant+member locks.
    """
    active_grant = aliased(Consent)
    superseded_by_regrant = exists(
        select(1).where(
            active_grant.tenant_id == Consent.tenant_id,
            active_grant.member_id == Consent.member_id,
            active_grant.scope_item == SCOPE_INGESTION,
            active_grant.consent_version == CONSENT_VERSION,
            active_grant.withdrawn_at == None,
        )
    )
    return (
        Consent.scope_item == SCOPE_INGESTION,
        Consent.consent_version == CONSENT_VERSION,
        Consent.withdrawn_at != None,
        Consent.purged_at == None,
        Consent.legacy_unreconciled == False,
        ~superseded_by_regrant,
    )


def _count_pending_purge_deadlines(
    session: Session, *, current: datetime
) -> tuple[int, int, int]:
    """Return zero-PII ``(total_pending, approaching_deadline, overdue)`` counts."""
    base_filters = _actionable_pending_purge_filters()
    warn_cutoff = current - timedelta(hours=PURGE_SLA_WARNING_HOURS)
    breach_cutoff = current - timedelta(hours=PURGE_SLA_BREACH_HOURS)
    total_pending = int(
        session.exec(select(func.count()).select_from(Consent).where(*base_filters)).one()
    )
    overdue = int(
        session.exec(
            select(func.count())
            .select_from(Consent)
            .where(*base_filters, cast(Any, Consent.withdrawn_at) <= breach_cutoff)
        ).one()
    )
    approaching = int(
        session.exec(
            select(func.count())
            .select_from(Consent)
            .where(
                *base_filters,
                cast(Any, Consent.withdrawn_at) <= warn_cutoff,
                cast(Any, Consent.withdrawn_at) > breach_cutoff,
            )
        ).one()
    )
    return total_pending, approaching, overdue


def _fetch_actionable_purge_batch(
    session: Session,
    *,
    batch_size: int,
    cursor: tuple[datetime, uuid.UUID] | None,
) -> tuple[list[tuple[uuid.UUID, uuid.UUID, uuid.UUID, datetime]], bool]:
    """Fetch one bounded page of actionable pending obligations after ``cursor``.

    Returns ``(rows, wrapped)`` where ``wrapped`` is True when the query
    restarted from the beginning because no rows remained after ``cursor``.
    """
    base_filters = _actionable_pending_purge_filters()
    stmt = (
        select(
            Consent.id,
            Consent.tenant_id,
            Consent.member_id,
            cast(Any, Consent.withdrawn_at),
        )
        .where(*base_filters)
        .order_by(
            cast(Any, Consent.withdrawn_at).asc(),
            cast(Any, Consent.id).asc(),
        )
        .limit(batch_size)
    )
    wrapped = False
    if cursor is not None:
        last_withdrawn_at, last_id = cursor
        after_cursor = or_(
            cast(Any, Consent.withdrawn_at) > last_withdrawn_at,
            and_(
                cast(Any, Consent.withdrawn_at) == last_withdrawn_at,
                cast(Any, Consent.id) > last_id,
            ),
        )
        rows = list(session.exec(stmt.where(after_cursor)).all())
        if not rows:
            # Cursor reached or passed the tail; wrap once to the oldest rows.
            rows = list(session.exec(stmt).all())
            wrapped = True
    else:
        rows = list(session.exec(stmt).all())
    return rows, wrapped


async def run_pending_purge_recovery_sweep(
    ctx: dict[str, Any],
    *,
    batch_size: int = PURGE_RECOVERY_BATCH_SIZE,
    min_failed_age_seconds: float = PURGE_RECOVERY_RETRY_COOLDOWN_SECONDS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Bounded periodic recovery for pending ingestion purge obligations (#177).

    Filters out superseded (re-granted) rows in SQL before ``COUNT(*)`` and
    ``LIMIT`` so only actionable obligations count toward SLA alerts or consume
    batch slots. Advances a per-engine keyset cursor across consecutive sweeps
    so blocked actionable rows (cooldown, queued, in-progress, or errors) cannot
    indefinitely starve newer eligible obligations. Each selected
    ``(tenant_id, member_id, consent_id)`` tuple is still re-checked under
    tenant+member locks by ``recover_pending_member_purge``.
    """
    del ctx
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    active_engine = engine
    prev_cursor = _purge_recovery_cursors.get(active_engine)

    with Session(active_engine) as scan_session:
        total_pending, approaching, overdue = _count_pending_purge_deadlines(
            scan_session, current=current
        )
        obligations, wrapped = (
            _fetch_actionable_purge_batch(
                scan_session,
                batch_size=batch_size,
                cursor=prev_cursor,
            )
            if total_pending > 0
            else ([], False)
        )

    marker_key_ready = is_marker_key_configured()
    cursor_wrapped = False
    if total_pending == 0:
        _purge_recovery_cursors.pop(active_engine, None)
        cursor_wrapped = prev_cursor is not None

    summary: dict[str, Any] = {
        "total_pending": total_pending,
        "scanned": len(obligations),
        "enqueued": 0,
        "already_queued": 0,
        "already_in_progress": 0,
        "completed_inline": 0,
        "already_purged": 0,
        "skipped_regranted": 0,
        "skipped_other": 0,
        "pending_unavailable": 0,
        "errors": 0,
        "approaching_deadline": approaching,
        "overdue": overdue,
        "marker_key_ready": marker_key_ready,
        "cursor_wrapped": cursor_wrapped,
    }

    if not marker_key_ready:
        summary["pending_unavailable"] = len(obligations)
        if total_pending > 0:
            logger.error(
                "pending purge recovery paused: marker key unavailable "
                "(total_pending=%d, approaching=%d, overdue=%d)",
                total_pending,
                approaching,
                overdue,
            )
        return summary

    if obligations:
        if len(obligations) < batch_size:
            _purge_recovery_cursors.pop(active_engine, None)
            summary["cursor_wrapped"] = True
        else:
            last_id, _last_tid, _last_mid, last_withdrawn_at = obligations[-1]
            _purge_recovery_cursors[active_engine] = (last_withdrawn_at, last_id)
            summary["cursor_wrapped"] = wrapped

    for consent_id, tenant_id, member_id, _withdrawn_at in obligations:
        try:
            with Session(active_engine) as obligation_session:
                status = await recover_pending_member_purge(
                    obligation_session,
                    tenant_id=tenant_id,
                    member_id=member_id,
                    withdrawn_consent_id=consent_id,
                    min_failed_age_seconds=min_failed_age_seconds,
                )
        except Exception as exc:  # noqa: BLE001 - isolate obligation errors
            summary["errors"] += 1
            logger.error(
                "pending purge recovery failed for obligation (error_type=%s)",
                type(exc).__name__,
            )
            continue

        if status == "enqueued":
            summary["enqueued"] += 1
        elif status == "already_queued":
            summary["already_queued"] += 1
        elif status == "already_in_progress":
            summary["already_in_progress"] += 1
        elif status == "completed":
            summary["completed_inline"] += 1
        elif status == "already_purged":
            summary["already_purged"] += 1
        elif status == "skipped_regranted":
            summary["skipped_regranted"] += 1
        elif status == "pending_unavailable":
            summary["pending_unavailable"] += 1
        else:
            summary["skipped_other"] += 1

    if overdue > 0:
        logger.error(
            "pending ingestion purge obligations exceeded 24h deadline "
            "(overdue=%d, approaching=%d, scanned=%d, enqueued=%d, "
            "completed_inline=%d, pending_unavailable=%d, errors=%d)",
            overdue,
            approaching,
            summary["scanned"],
            summary["enqueued"],
            summary["completed_inline"],
            summary["pending_unavailable"],
            summary["errors"],
        )
    elif approaching > 0:
        logger.warning(
            "pending ingestion purge obligations approaching 24h deadline "
            "(approaching=%d, scanned=%d, enqueued=%d, "
            "completed_inline=%d, pending_unavailable=%d, errors=%d)",
            approaching,
            summary["scanned"],
            summary["enqueued"],
            summary["completed_inline"],
            summary["pending_unavailable"],
            summary["errors"],
        )
    elif summary["scanned"] > 0:
        logger.info(
            "pending purge recovery sweep finished "
            "(scanned=%d, enqueued=%d, already_queued=%d, already_in_progress=%d, "
            "completed_inline=%d, already_purged=%d, skipped_regranted=%d, "
            "pending_unavailable=%d, errors=%d)",
            summary["scanned"],
            summary["enqueued"],
            summary["already_queued"],
            summary["already_in_progress"],
            summary["completed_inline"],
            summary["already_purged"],
            summary["skipped_regranted"],
            summary["pending_unavailable"],
            summary["errors"],
        )
    return summary


async def run_retention_job(ctx: dict[str, Any]) -> dict[str, int]:
    """Daily retention sweep (issue #70). Returns per-rule deleted counts."""
    with Session(engine) as session:
        return run_retention(session)


async def verify_worker_marker_key_startup(ctx: dict[str, Any]) -> None:
    """Fail fast on worker boot if the marker HMAC key ring is not ready."""
    del ctx
    with Session(engine) as session:
        verify_runtime_marker_key_readiness(session)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        process_webhook_event,
        evaluate_tenant_rules,
        run_rules_sweep,
        purge_member_job,
        run_pending_purge_recovery_sweep,
        run_retention_job,
    ]
    on_startup: ClassVar[Any] = verify_worker_marker_key_startup
    cron_jobs: ClassVar[list[Any]] = [
        cron(
            run_pending_purge_recovery_sweep,
            minute={0, 15, 30, 45},
            unique=True,
        ),
        cron(run_retention_job, hour=3, minute=17, unique=True),
        cron(run_rules_sweep, minute=0, unique=True),
    ]
    redis_settings: ClassVar[RedisSettings] = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 300
