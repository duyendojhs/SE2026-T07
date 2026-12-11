"""Enqueue stored webhook events for the ARQ worker."""

from __future__ import annotations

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
