"""Enqueue stored webhook events and rule runs for the ARQ worker."""

from __future__ import annotations

from datetime import timedelta

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import settings


async def enqueue_webhook_event(delivery_id: str) -> bool:
    """Queue processing for one delivery. Returns False when Redis/worker
    is unavailable so the caller can fall back to inline processing.

    The job id is deterministic per delivery (`webhook:<delivery_id>`),
    so a duplicated enqueue cannot run the same job twice concurrently.
    """
    try:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        try:
            await pool.enqueue_job(
                "process_webhook_event",
                delivery_id,
                _job_id=f"webhook:{delivery_id}",
            )
        finally:
            await pool.close()
    except Exception:  # noqa: BLE001 - caller falls back to inline processing
        return False
    return True


async def enqueue_member_purge(
    tenant_id: str, member_id: str, withdrawn_consent_id: str
) -> bool:
    """Queue the withdrawal purge for one consent withdrawal (scope a).

    Job id ``purge:<tenant>:<member>:<consent_id>`` deduplicates retries of
    the same withdrawal without colliding across later grant/withdraw cycles.
    Returns False when Redis/the worker is unavailable.
    """
    try:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        try:
            await pool.enqueue_job(
                "purge_member_job",
                tenant_id,
                member_id,
                withdrawn_consent_id,
                _job_id=f"purge:{tenant_id}:{member_id}:{withdrawn_consent_id}",
            )
        finally:
            await pool.close()
    except Exception:  # noqa: BLE001 - caller falls back to inline processing
        return False
    return True


async def enqueue_tenant_rules(tenant_id: str, *, defer_seconds: int = 30) -> bool:
    """Queue a debounced rule evaluation for one tenant.

    The job id `rules:<tenant_id>` dedupes bursts of webhook events while
    `_defer_by` delays the run; an already queued job keeps its timer
    (no trailing edge). Returns False when Redis/the worker is unavailable.
    """
    try:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        try:
            await pool.enqueue_job(
                "evaluate_tenant_rules",
                tenant_id,
                _job_id=f"rules:{tenant_id}",
                _defer_by=timedelta(seconds=defer_seconds),
            )
        finally:
            await pool.close()
    except Exception:  # noqa: BLE001 - caller falls back to inline processing
        return False
    return True
