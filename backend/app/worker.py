"""ARQ worker: process stored webhook events and evaluate rules.

Run with:  arq app.worker.WorkerSettings
The worker never runs migrations; compose starts it after the backend
service has applied them (same image, overridden command).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, ClassVar

from arq import Retry
from arq.connections import RedisSettings
from arq.cron import cron
from sqlmodel import Session, select

from app.core.config import settings
from app.db import engine
from app.ingestion.privacy import WithdrawalMarkerKeyError
from app.ingestion.processor import process_raw_event
from app.ingestion.queue import enqueue_tenant_rules
from app.ingestion.retention import execute_member_purge, run_retention
from app.models import RawEvent, Tenant
from app.rules.runner import execute_rules

logger = logging.getLogger(__name__)
RULES_DEBOUNCE_SECONDS = 30
PURGE_KEY_RETRY_DEFER_SECONDS = 60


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
        tenant_id = event.tenant_id
        result = process_raw_event(session, event, skip_if_processed=True)
        if result != "error":
            session.commit()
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
        except WithdrawalMarkerKeyError:
            logger.error(
                "member purge deferred due to unavailable or invalid withdrawal marker key configuration"
            )
            raise Retry(defer=PURGE_KEY_RETRY_DEFER_SECONDS) from None
        except ValueError:
            return {"status": "not_found"}
    return {"status": status, **counts}


async def run_retention_job(ctx: dict[str, Any]) -> dict[str, int]:
    """Daily retention sweep (issue #70). Returns per-rule deleted counts."""
    with Session(engine) as session:
        return run_retention(session)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        process_webhook_event,
        evaluate_tenant_rules,
        run_rules_sweep,
        purge_member_job,
        run_retention_job,
    ]
    cron_jobs: ClassVar[list[Any]] = [
        cron(run_retention_job, hour=3, minute=17, unique=True),
        cron(run_rules_sweep, minute=0, unique=True),
    ]
    redis_settings: ClassVar[RedisSettings] = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 300
