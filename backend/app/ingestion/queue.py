"""Enqueue stored webhook events, rule runs, and recoverable purge jobs for ARQ."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.constants import (
    in_progress_key_prefix,
    job_key_prefix,
    result_key_prefix,
    retry_key_prefix,
)
from arq.jobs import DeserializationError, deserialize_result, serialize_job
from arq.utils import timestamp_ms

from app.core.config import settings
from app.ingestion.privacy import (
    WithdrawalMarkerKeyError,
    active_withdrawal_marker_key,
)

logger = logging.getLogger(__name__)

PurgeEnqueueStatus = Literal[
    "enqueued",
    "already_queued",
    "already_in_progress",
    "terminal_failed",
    "terminal_complete",
    "unavailable",
]

_SCHEDULED_STATUSES: frozenset[PurgeEnqueueStatus] = frozenset(
    {"enqueued", "already_queued", "already_in_progress"}
)

# Atomically replace a verified failed terminal result with a fresh job ONLY
# when the exact failed bytes still match and no queued/in-progress/job entry
# exists for the same deterministic job ID.
_RECOVER_FAILED_JOB_LUA = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then
  return 0
end
if redis.call('EXISTS', KEYS[2]) == 1 then
  return 0
end
if redis.call('EXISTS', KEYS[3]) == 1 then
  return 0
end
if redis.call('ZSCORE', KEYS[5], ARGV[2]) ~= false then
  return 0
end
redis.call('DEL', KEYS[1], KEYS[4])
redis.call('PSETEX', KEYS[2], ARGV[3], ARGV[5])
redis.call('ZADD', KEYS[5], ARGV[4], ARGV[2])
return 1
"""


class PurgeJobTerminalError(RuntimeError):
    """Raised when a deterministic purge job holds a terminal Redis result."""

    def __init__(self, status: Literal["terminal_failed", "terminal_complete"]) -> None:
        super().__init__(f"purge job reached terminal state: {status}")
        self.status: Literal["terminal_failed", "terminal_complete"] = status


def is_marker_key_configured() -> bool:
    """Return True when the active withdrawal marker HMAC key ring is valid."""
    try:
        active_withdrawal_marker_key()
        return True
    except WithdrawalMarkerKeyError:
        return False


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


async def _inspect_job_state(
    pool: ArqRedis, job_id: str
) -> tuple[bytes | None, bool, float | None, bool]:
    queue_name = pool.default_queue_name
    async with pool.pipeline(transaction=True) as pipe:
        pipe.get(result_key_prefix + job_id)
        pipe.exists(in_progress_key_prefix + job_id)
        pipe.zscore(queue_name, job_id)
        pipe.exists(job_key_prefix + job_id)
        raw_result, in_progress_exists, queue_score, job_exists = await pipe.execute()
    return (
        raw_result if isinstance(raw_result, bytes) else None,
        bool(in_progress_exists),
        float(queue_score) if queue_score is not None else None,
        bool(job_exists),
    )


def _matches_purge_job_target(
    info: Any,
    *,
    tenant_id: str,
    member_id: str,
    withdrawn_consent_id: str,
) -> bool:
    if info.function != "purge_member_job":
        return False
    args = tuple(info.args or ())
    return args == (tenant_id, member_id, withdrawn_consent_id)


async def _recover_failed_job(
    pool: ArqRedis,
    *,
    job_id: str,
    raw_result: bytes,
    tenant_id: str,
    member_id: str,
    withdrawn_consent_id: str,
) -> bool:
    enqueue_ms = timestamp_ms()
    expires_ms = int(pool.expires_extra_ms)
    job_bytes = serialize_job(
        "purge_member_job",
        (tenant_id, member_id, withdrawn_consent_id),
        {},
        None,
        enqueue_ms,
        serializer=pool.job_serializer,
    )
    res: Any = await cast(Any, pool).eval(
        _RECOVER_FAILED_JOB_LUA,
        5,
        result_key_prefix + job_id,
        job_key_prefix + job_id,
        in_progress_key_prefix + job_id,
        retry_key_prefix + job_id,
        pool.default_queue_name,
        raw_result,
        job_id,
        expires_ms,
        enqueue_ms,
        job_bytes,
    )
    return int(res) == 1


async def enqueue_member_purge_status(
    tenant_id: str,
    member_id: str,
    withdrawn_consent_id: str,
    *,
    allow_failed_recovery: bool = False,
    min_failed_age_seconds: float = 0.0,
) -> PurgeEnqueueStatus:
    """Queue or inspect the deterministic purge job for one withdrawal generation.

    Returns an explicit status so callers never report ``scheduled`` when
    ``enqueue_job`` returns ``None`` due to a terminal result or orphaned key.
    When ``allow_failed_recovery=True`` and Redis holds a verified failed
    terminal result matching ``(tenant_id, member_id, withdrawn_consent_id)``,
    atomically replaces that exact failed result via Lua CAS. When
    ``min_failed_age_seconds > 0``, recent failures wait until the cooldown
    window elapses to prevent retry storms across worker replicas.
    """
    job_id = f"purge:{tenant_id}:{member_id}:{withdrawn_consent_id}"
    try:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        try:
            for _attempt in range(2):
                job = await pool.enqueue_job(
                    "purge_member_job",
                    tenant_id,
                    member_id,
                    withdrawn_consent_id,
                    _job_id=job_id,
                )
                if job is not None:
                    return "enqueued"

                (
                    raw_result,
                    in_progress,
                    queue_score,
                    job_exists,
                ) = await _inspect_job_state(pool, job_id)
                if raw_result is not None:
                    try:
                        info = deserialize_result(
                            raw_result, deserializer=pool.job_deserializer
                        )
                    except (DeserializationError, Exception):  # noqa: BLE001
                        logger.error(
                            "purge job terminal result could not be deserialized"
                        )
                        return "terminal_failed"
                    if not _matches_purge_job_target(
                        info,
                        tenant_id=tenant_id,
                        member_id=member_id,
                        withdrawn_consent_id=withdrawn_consent_id,
                    ):
                        logger.error(
                            "purge job terminal result does not match target obligation"
                        )
                        return "terminal_failed"
                    if info.success:
                        return "terminal_complete"
                    if allow_failed_recovery:
                        if min_failed_age_seconds > 0:
                            finish_time = info.finish_time
                            if finish_time.tzinfo is None:
                                finish_time = finish_time.replace(tzinfo=UTC)
                            age_seconds = (
                                datetime.now(UTC) - finish_time
                            ).total_seconds()
                            if age_seconds < min_failed_age_seconds:
                                logger.info(
                                    "skipping purge job recovery during failure cooldown"
                                )
                                return "terminal_failed"
                        recovered = await _recover_failed_job(
                            pool,
                            job_id=job_id,
                            raw_result=raw_result,
                            tenant_id=tenant_id,
                            member_id=member_id,
                            withdrawn_consent_id=withdrawn_consent_id,
                        )
                        if recovered:
                            logger.warning(
                                "recovered terminal failed purge job via atomic CAS"
                            )
                            return "enqueued"
                        # Another caller or worker transitioned the key; re-inspect once.
                        (
                            raw2,
                            in_prog2,
                            q_score2,
                            _job_exists2,
                        ) = await _inspect_job_state(pool, job_id)
                        if in_prog2:
                            return "already_in_progress"
                        if q_score2 is not None:
                            return "already_queued"
                        if raw2 is not None:
                            try:
                                info2 = deserialize_result(
                                    raw2, deserializer=pool.job_deserializer
                                )
                            except (DeserializationError, Exception):  # noqa: BLE001
                                return "terminal_failed"
                            if not _matches_purge_job_target(
                                info2,
                                tenant_id=tenant_id,
                                member_id=member_id,
                                withdrawn_consent_id=withdrawn_consent_id,
                            ):
                                return "terminal_failed"
                            return (
                                "terminal_complete"
                                if info2.success
                                else "terminal_failed"
                            )
                        continue
                    return "terminal_failed"
                if in_progress:
                    return "already_in_progress"
                if queue_score is not None:
                    return "already_queued"
                if job_exists:
                    # Transient orphaned job key without queue score or result.
                    return "unavailable"
            return "unavailable"
        finally:
            await pool.close()
    except Exception:  # noqa: BLE001 - caller falls back to inline processing
        return "unavailable"


async def enqueue_member_purge(
    tenant_id: str, member_id: str, withdrawn_consent_id: str
) -> bool:
    """Queue the withdrawal purge for one consent withdrawal (scope a).

    Returns ``True`` only when a job was newly enqueued or is confirmed queued
    or in progress, and ``False`` when Redis is unavailable (or the job key is
    orphaned) so the caller can fall back to inline processing. Raises
    ``PurgeJobTerminalError`` for ``terminal_failed`` or ``terminal_complete``
    results so callers never confuse terminal states with Redis unavailability.
    """
    status = await enqueue_member_purge_status(
        tenant_id,
        member_id,
        withdrawn_consent_id,
        allow_failed_recovery=is_marker_key_configured(),
    )
    if status in _SCHEDULED_STATUSES:
        return True
    if status in ("terminal_failed", "terminal_complete"):
        raise PurgeJobTerminalError(status)
    return False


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
