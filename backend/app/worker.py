"""ARQ worker: process stored webhook events asynchronously.

Run with:  arq app.worker.WorkerSettings
The worker never runs migrations; compose starts it after the backend
service has applied them (same image, overridden command).
"""

from __future__ import annotations

from typing import Any, ClassVar

from arq.connections import RedisSettings
from arq.cron import cron
from sqlmodel import Session, select

from app.core.config import settings
from app.db import engine
from app.ingestion.processor import process_raw_event
from app.ingestion.retention import run_retention
from app.models import RawEvent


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
        return result


async def run_retention_job(ctx: dict[str, Any]) -> dict[str, int]:
    """Daily retention sweep (issue #70). Returns per-rule deleted counts."""
    with Session(engine) as session:
        return run_retention(session)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [process_webhook_event, run_retention_job]
    cron_jobs: ClassVar[list[Any]] = [cron(run_retention_job, hour=3, minute=17, unique=True)]
    redis_settings: ClassVar[RedisSettings] = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 10
    job_timeout = 300
