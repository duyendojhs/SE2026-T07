"""ARQ worker: process stored webhook events and evaluate rules.

Run with:  arq app.worker.WorkerSettings
The worker never runs migrations; compose starts it after the backend
service has applied them (same image, overridden command).
"""

from __future__ import annotations

import uuid
from typing import Any, ClassVar

from arq.connections import RedisSettings
from arq.cron import cron
from sqlmodel import Session, select

from app.consents.service import (
    CONSENT_VERSION,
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
            allow_multiple_pending=True,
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
        run_retention_job,
    ]
    on_startup: ClassVar[Any] = verify_worker_marker_key_startup
    cron_jobs: ClassVar[list[Any]] = [
        cron(run_retention_job, hour=3, minute=17, unique=True),
        cron(run_rules_sweep, minute=0, unique=True),
    ]
    redis_settings: ClassVar[RedisSettings] = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 300
