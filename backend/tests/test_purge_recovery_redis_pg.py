"""Isolated real Redis + PostgreSQL integration tests for purge recovery (#177).

Requires EXPLICIT opt-in via:
- ``RUN_REDIS_PG_INTEGRATION=1``
- ``TEST_REDIS_URL`` pointing to a dedicated loopback Redis instance
- ``DATABASE_URL`` pointing to a reachable PostgreSQL server with ``CREATEDB``

Never reads ``REDIS_URL`` or ``settings.redis_url`` automatically, never consumes
from the default ``arq:queue``, and never calls ``FLUSHDB`` or ``FLUSHALL``.
Each test creates an isolated disposable PostgreSQL database and a unique ARQ
queue namespace, and deletes only keys created by that test.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
import redis
from alembic.config import Config
from arq import create_pool as arq_create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.constants import (
    in_progress_key_prefix,
    job_key_prefix,
    result_key_prefix,
    retry_key_prefix,
)
from arq.jobs import Job, JobStatus
from arq.worker import Worker, func
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, select

from alembic import command
from app import worker as worker_module
from app.audit.service import AuditService
from app.consents.service import (
    SCOPE_INGESTION,
    grant_consent,
    withdraw_consent,
)
from app.core.config import settings
from app.ingestion import queue as queue_module
from app.ingestion.privacy import (
    WithdrawalMarkerKeyError,
    compute_login_marker_hmac,
    compute_marker_key_fingerprint,
)
from app.ingestion.queue import enqueue_member_purge_status
from app.models import (
    AuditLog,
    Consent,
    Member,
    Tenant,
    WithdrawalLoginMarker,
)

MARKER_SECRET = "test-only-redis-pg-marker-hmac-secret-32b"
MARKER_KEY_ID = "v1"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_OPT_IN_ENV = "RUN_REDIS_PG_INTEGRATION"
_TEST_REDIS_URL_ENV = "TEST_REDIS_URL"


@dataclass
class IsolatedRedisPgEnv:
    redis_url: str
    engine: Engine
    queue_name: str
    tracked_job_ids: list[str] = field(default_factory=list)
    extra_queues: list[str] = field(default_factory=list)

    @property
    def health_check_key(self) -> str:
        return f"{self.queue_name}:health-check"


def _drop_disposable_db(parent_url: URL, db_name: str) -> None:
    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db_name AND pid <> pg_backend_pid()"
                ),
                {"db_name": db_name},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
    finally:
        admin.dispose()


def _require_isolated_redis_url() -> str:
    """Require explicit opt-in and dedicated loopback ``TEST_REDIS_URL``."""
    if os.environ.get(_OPT_IN_ENV) != "1":
        pytest.skip(
            f"Real Redis integration tests require {_OPT_IN_ENV}=1"
        )
    redis_url = os.environ.get(_TEST_REDIS_URL_ENV, "").strip()
    if not redis_url:
        pytest.skip(
            f"Dedicated loopback {_TEST_REDIS_URL_ENV} is required "
            "(never falls back to REDIS_URL)"
        )
    parsed = urlparse(redis_url)
    if parsed.scheme not in {"redis", "rediss"} or parsed.hostname not in _LOOPBACK_HOSTS:
        pytest.skip(
            f"{_TEST_REDIS_URL_ENV} must point to a loopback Redis instance"
        )
    client = redis.Redis.from_url(
        redis_url, socket_connect_timeout=0.5, socket_timeout=1.0
    )
    try:
        client.ping()
    except (redis.RedisError, OSError):
        pytest.skip(f"Dedicated Redis at {_TEST_REDIS_URL_ENV} is not reachable")
    finally:
        client.close()
    return redis_url


def _cleanup_redis_namespace(
    redis_url: str, *, job_ids: list[str], queues: list[str]
) -> None:
    """Delete ONLY keys and queue entries created inside test-owned namespaces."""
    if not job_ids and not queues:
        return
    client = redis.Redis.from_url(
        redis_url, socket_connect_timeout=0.5, socket_timeout=1.0
    )
    try:
        keys: list[str] = []
        for job_id in job_ids:
            keys.extend(
                [
                    job_key_prefix + job_id,
                    result_key_prefix + job_id,
                    in_progress_key_prefix + job_id,
                    retry_key_prefix + job_id,
                ]
            )
        for qname in queues:
            if qname == "arq:queue":
                raise AssertionError("Refusing to clean up default arq:queue")
            if job_ids:
                client.zrem(qname, *job_ids)
            keys.append(f"{qname}:health-check")
        if keys:
            client.delete(*keys)
    finally:
        client.close()


@pytest.fixture
def redis_pg_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[IsolatedRedisPgEnv, None, None]:
    redis_url = _require_isolated_redis_url()
    parent_url_str = os.environ.get("DATABASE_URL") or settings.database_url
    if not parent_url_str.startswith("postgresql"):
        pytest.skip("PostgreSQL DATABASE_URL not configured")
    parent_url = make_url(parent_url_str)
    probe = create_engine(parent_url, poolclass=NullPool, pool_pre_ping=True)
    try:
        with probe.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable")
    finally:
        probe.dispose()

    db_name = f"test_rpg_{uuid.uuid4().hex[:12]}"
    isolated_url = parent_url.set(database=db_name).render_as_string(hide_password=False)
    queue_name = f"arq:test-purge:{uuid.uuid4().hex[:16]}"
    created = False
    eng: Engine | None = None
    env_ctx: IsolatedRedisPgEnv | None = None

    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
            created = True
    finally:
        admin.dispose()

    async def _namespaced_create_pool(
        settings_: RedisSettings | None = None,
        **kwargs: Any,
    ) -> ArqRedis:
        requested = kwargs.pop("default_queue_name", queue_name)
        if requested == "arq:queue":
            raise AssertionError("Integration test attempted to use default arq:queue")
        return await arq_create_pool(
            settings_, default_queue_name=requested, **kwargs
        )

    try:
        monkeypatch.setattr(settings, "database_url", isolated_url)
        monkeypatch.setenv("DATABASE_URL", isolated_url)
        monkeypatch.setattr(settings, "redis_url", redis_url)
        monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        monkeypatch.setattr(settings, "withdrawal_marker_key_id", MARKER_KEY_ID)
        monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
        monkeypatch.setattr(queue_module, "create_pool", _namespaced_create_pool)

        cfg = Config()
        cfg.set_main_option(
            "script_location", str(Path(__file__).resolve().parents[1] / "alembic")
        )
        command.upgrade(cfg, "head")
        eng = create_engine(isolated_url, pool_size=6, max_overflow=0, pool_pre_ping=True)
        with eng.connect() as chk:
            active_db = str(chk.execute(text("SELECT current_database()")).scalar_one())
        if active_db != db_name:
            raise RuntimeError(f"expected isolated DB {db_name!r}, got {active_db!r}")
        monkeypatch.setattr(worker_module, "engine", eng)
        env_ctx = IsolatedRedisPgEnv(
            redis_url=redis_url,
            engine=eng,
            queue_name=queue_name,
        )
        yield env_ctx
    finally:
        if env_ctx is not None:
            _cleanup_redis_namespace(
                redis_url,
                job_ids=env_ctx.tracked_job_ids,
                queues=[env_ctx.queue_name, *env_ctx.extra_queues],
            )
        if eng is not None:
            eng.dispose()
        if created:
            _drop_disposable_db(parent_url, db_name)


def _seed_withdrawn_member(
    eng: Engine, *, slug: str, github_id: int, login: str
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    with Session(eng) as session:
        tenant = Tenant(slug=f"{slug}-{uuid.uuid4().hex[:6]}", name=slug)
        session.add(tenant)
        session.flush()
        member = Member(
            tenant_id=tenant.id,
            github_id=github_id,
            login=login,
            display_name=f"Display {login}",
            role="owner",
        )
        session.add(member)
        session.flush()
        grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
        withdrawn, _ = withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
        assert withdrawn is not None
        session.commit()
        return tenant.id, member.id, withdrawn.id


async def _run_arq_worker_burst(
    redis_url: str,
    *,
    queue_name: str,
    on_startup: Any = None,
    max_tries: int = 1,
) -> None:
    if queue_name == "arq:queue":
        raise AssertionError("Refusing to run test worker on default arq:queue")
    worker = Worker(
        [func(worker_module.purge_member_job, name="purge_member_job", max_tries=max_tries)],
        queue_name=queue_name,
        health_check_key=f"{queue_name}:health-check",
        redis_settings=RedisSettings.from_dsn(redis_url),
        on_startup=on_startup,
        burst=True,
        poll_delay=0.03,
        handle_signals=False,
    )
    await worker.async_run()
    await worker.pool.aclose()


def test_integration_skips_safely_without_explicit_opt_in_and_dedicated_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never auto-connects to REDIS_URL just because it points to localhost."""
    monkeypatch.delenv(_OPT_IN_ENV, raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.delenv(_TEST_REDIS_URL_ENV, raising=False)
    with pytest.raises(pytest.skip.Exception, match=_OPT_IN_ENV):
        _require_isolated_redis_url()

    monkeypatch.setenv(_OPT_IN_ENV, "1")
    with pytest.raises(pytest.skip.Exception, match=_TEST_REDIS_URL_ENV):
        _require_isolated_redis_url()

    monkeypatch.setenv(_TEST_REDIS_URL_ENV, "redis://example.invalid:6379/0")
    with pytest.raises(pytest.skip.Exception, match="loopback"):
        _require_isolated_redis_url()


def test_redis_pg_worker_leaves_unrelated_jobs_and_results_untouched(
    redis_pg_env: IsolatedRedisPgEnv,
) -> None:
    """Isolated worker never consumes jobs from default arq:queue or alters unrelated results."""
    raw = redis.Redis.from_url(
        redis_pg_env.redis_url, socket_connect_timeout=1.0, socket_timeout=2.0
    )
    unrelated_job_id = f"unrelated:{uuid.uuid4().hex}"
    unrelated_result_key = result_key_prefix + f"unrelated-res:{uuid.uuid4().hex}"
    unrelated_result_payload = b"synthetic-unrelated-result-bytes"
    raw.set(unrelated_result_key, unrelated_result_payload)

    async def scenario() -> None:
        default_pool = await arq_create_pool(
            RedisSettings.from_dsn(redis_pg_env.redis_url),
            default_queue_name="arq:queue",
        )
        try:
            job = await default_pool.enqueue_job(
                "unrelated_synthetic_task", _job_id=unrelated_job_id
            )
            assert job is not None
            assert await job.status() == JobStatus.queued

            # Run the test worker on its dedicated isolated queue.
            await _run_arq_worker_burst(
                redis_pg_env.redis_url, queue_name=redis_pg_env.queue_name
            )

            # Unrelated job stays queued; unrelated result bytes stay identical.
            assert await job.status() == JobStatus.queued
            assert await job.result_info() is None
            assert raw.get(unrelated_result_key) == unrelated_result_payload
        finally:
            await default_pool.aclose()

    try:
        asyncio.run(scenario())
    finally:
        # Remove only the synthetic keys created by this test.
        raw.zrem("arq:queue", unrelated_job_id)
        raw.delete(
            job_key_prefix + unrelated_job_id,
            result_key_prefix + unrelated_job_id,
            in_progress_key_prefix + unrelated_job_id,
            retry_key_prefix + unrelated_job_id,
            unrelated_result_key,
        )
        raw.close()


def test_redis_pg_concurrent_namespaces_cannot_consume_each_others_jobs(
    redis_pg_env: IsolatedRedisPgEnv,
) -> None:
    """Two concurrent test namespaces on the same Redis never cross-consume."""
    other_queue = f"arq:test-purge:{uuid.uuid4().hex[:16]}"
    redis_pg_env.extra_queues.append(other_queue)
    t1, m1, c1 = _seed_withdrawn_member(
        redis_pg_env.engine, slug="rpg-ns-a", github_id=9511, login="alice"
    )
    t2, m2, c2 = _seed_withdrawn_member(
        redis_pg_env.engine, slug="rpg-ns-b", github_id=9512, login="bob"
    )
    job_a_id = f"purge:{t1}:{m1}:{c1}"
    job_b_id = f"purge:{t2}:{m2}:{c2}"
    redis_pg_env.tracked_job_ids.extend([job_a_id, job_b_id])

    async def scenario() -> None:
        pool_a = await arq_create_pool(
            RedisSettings.from_dsn(redis_pg_env.redis_url),
            default_queue_name=redis_pg_env.queue_name,
        )
        pool_b = await arq_create_pool(
            RedisSettings.from_dsn(redis_pg_env.redis_url),
            default_queue_name=other_queue,
        )
        try:
            assert (
                await pool_a.enqueue_job(
                    "purge_member_job", str(t1), str(m1), str(c1), _job_id=job_a_id
                )
                is not None
            )
            assert (
                await pool_b.enqueue_job(
                    "purge_member_job", str(t2), str(m2), str(c2), _job_id=job_b_id
                )
                is not None
            )

            # Worker A consumes ONLY queue A; job B remains queued and bob stays unpurged.
            await _run_arq_worker_burst(
                redis_pg_env.redis_url, queue_name=redis_pg_env.queue_name
            )
            assert await Job(job_a_id, pool_a, _queue_name=redis_pg_env.queue_name).status() == JobStatus.complete
            assert await Job(job_b_id, pool_b, _queue_name=other_queue).status() == JobStatus.queued

            with Session(redis_pg_env.engine) as chk:
                m1_mid = chk.get(Member, m1)
                m2_mid = chk.get(Member, m2)
                assert m1_mid is not None and m1_mid.login.startswith("withdrawn-")
                assert m2_mid is not None and m2_mid.login == "bob"

            # Worker B then consumes queue B cleanly.
            await _run_arq_worker_burst(
                redis_pg_env.redis_url, queue_name=other_queue
            )
            assert await Job(job_b_id, pool_b, _queue_name=other_queue).status() == JobStatus.complete
        finally:
            await pool_a.aclose()
            await pool_b.aclose()

    asyncio.run(scenario())


def test_redis_pg_terminal_failure_recovery_and_concurrent_requests(
    redis_pg_env: IsolatedRedisPgEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real Redis CAS + real ARQ purge worker + isolated PG16 end-to-end."""
    eng = redis_pg_env.engine
    t_id, m_id, c_id = _seed_withdrawn_member(
        eng, slug="rpg-cas", github_id=9501, login="alice"
    )
    args = (str(t_id), str(m_id), str(c_id))
    redis_pg_env.tracked_job_ids.append(f"purge:{':'.join(args)}")

    async def scenario() -> None:
        first = await enqueue_member_purge_status(*args)
        dup = await enqueue_member_purge_status(*args)
        assert first == "enqueued"
        assert dup == "already_queued"

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        await _run_arq_worker_burst(
            redis_pg_env.redis_url, queue_name=redis_pg_env.queue_name
        )

        after_fail = await enqueue_member_purge_status(*args)
        assert after_fail == "terminal_failed"

        with Session(eng) as chk:
            m_mid = chk.get(Member, m_id)
            c_mid = chk.get(Consent, c_id)
            assert m_mid is not None and m_mid.login == "alice" and m_mid.active is True
            assert c_mid is not None and c_mid.purged_at is None
            assert chk.exec(select(WithdrawalLoginMarker)).all() == []

        paused = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert paused["marker_key_ready"] is False
        assert paused["pending_unavailable"] == 1
        assert await enqueue_member_purge_status(*args) == "terminal_failed"

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        results = await asyncio.gather(
            enqueue_member_purge_status(*args, allow_failed_recovery=True),
            enqueue_member_purge_status(*args, allow_failed_recovery=True),
        )
        assert sorted(results) == ["already_queued", "enqueued"]

        await _run_arq_worker_burst(
            redis_pg_env.redis_url, queue_name=redis_pg_env.queue_name
        )
        assert await enqueue_member_purge_status(*args) == "terminal_complete"

        with Session(eng) as s:
            rec_status = await worker_module.recover_pending_member_purge(
                s,
                tenant_id=t_id,
                member_id=m_id,
                withdrawn_consent_id=c_id,
            )
        assert rec_status == "already_purged"

    asyncio.run(scenario())

    expected_fp = compute_marker_key_fingerprint(MARKER_SECRET.encode("utf-8"))
    expected_hmac = compute_login_marker_hmac(
        MARKER_SECRET.encode("utf-8"), t_id, "alice"
    )
    with Session(eng) as chk:
        m_fin = chk.get(Member, m_id)
        c_fin = chk.get(Consent, c_id)
        assert m_fin is not None and m_fin.login.startswith("withdrawn-")
        assert m_fin.active is False
        assert c_fin is not None and c_fin.purged_at is not None

        markers = chk.exec(select(WithdrawalLoginMarker)).all()
        assert len(markers) == 1
        assert markers[0].tenant_id == t_id
        assert markers[0].member_id == m_id
        assert markers[0].source_consent_id == c_id
        assert markers[0].key_id == MARKER_KEY_ID
        assert markers[0].key_fingerprint == expected_fp
        assert markers[0].login_hmac == expected_hmac

        audits = chk.exec(
            select(AuditLog).where(
                AuditLog.tenant_id == t_id,
                AuditLog.action == "member.personal_data_purged",
            )
        ).all()
        assert len(audits) == 1
        assert AuditService().verify(chk, tenant_id=t_id)["valid"] is True


def test_redis_pg_recovery_sweep_after_worker_failure_end_to_end(
    redis_pg_env: IsolatedRedisPgEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Periodic recovery sweep heals a real terminal Redis failure end-to-end."""
    eng = redis_pg_env.engine
    t_id, m_id, c_id = _seed_withdrawn_member(
        eng, slug="rpg-sweep", github_id=9502, login="bob"
    )
    args = (str(t_id), str(m_id), str(c_id))
    redis_pg_env.tracked_job_ids.append(f"purge:{':'.join(args)}")

    async def scenario() -> None:
        assert await enqueue_member_purge_status(*args) == "enqueued"
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        await _run_arq_worker_burst(
            redis_pg_env.redis_url, queue_name=redis_pg_env.queue_name
        )
        assert await enqueue_member_purge_status(*args) == "terminal_failed"

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        cooling = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=300
        )
        assert cooling["enqueued"] == 0
        assert cooling["pending_unavailable"] == 1

        res1 = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert res1["enqueued"] == 1
        res2 = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert res2["already_queued"] == 1
        assert res2["enqueued"] == 0

        await _run_arq_worker_burst(
            redis_pg_env.redis_url, queue_name=redis_pg_env.queue_name
        )
        res3 = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert res3["total_pending"] == 0
        assert res3["scanned"] == 0

    asyncio.run(scenario())

    with Session(eng) as chk:
        m_fin = chk.get(Member, m_id)
        assert m_fin is not None and m_fin.login.startswith("withdrawn-")
        assert len(chk.exec(select(WithdrawalLoginMarker)).all()) == 1
        audits = chk.exec(
            select(AuditLog).where(
                AuditLog.tenant_id == t_id,
                AuditLog.action == "member.personal_data_purged",
            )
        ).all()
        assert len(audits) == 1
        assert AuditService().verify(chk, tenant_id=t_id)["valid"] is True


def test_redis_pg_concurrent_regrant_prevents_recovery_purge(
    redis_pg_env: IsolatedRedisPgEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit re-grant prevents recovery sweep from re-enqueuing or purging."""
    eng = redis_pg_env.engine
    t_id, m_id, c_id = _seed_withdrawn_member(
        eng, slug="rpg-regrant", github_id=9503, login="carol"
    )
    args = (str(t_id), str(m_id), str(c_id))
    redis_pg_env.tracked_job_ids.append(f"purge:{':'.join(args)}")

    async def scenario() -> None:
        assert await enqueue_member_purge_status(*args) == "enqueued"
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        await _run_arq_worker_burst(
            redis_pg_env.redis_url, queue_name=redis_pg_env.queue_name
        )
        assert await enqueue_member_purge_status(*args) == "terminal_failed"

        with Session(eng) as s:
            grant_consent(s, t_id, m_id, SCOPE_INGESTION)
            s.commit()

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        res = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert res["total_pending"] == 0
        assert res["scanned"] == 0
        assert res["skipped_regranted"] == 0
        assert res["enqueued"] == 0
        assert await enqueue_member_purge_status(*args) == "terminal_failed"

    asyncio.run(scenario())

    with Session(eng) as chk:
        m_fin = chk.get(Member, m_id)
        c_fin = chk.get(Consent, c_id)
        assert m_fin is not None and m_fin.login == "carol" and m_fin.active is True
        assert c_fin is not None and c_fin.purged_at is None
        assert chk.exec(select(WithdrawalLoginMarker)).all() == []
        assert (
            chk.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == t_id,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
            == []
        )


def test_redis_pg_worker_startup_validates_marker_key_readiness(
    redis_pg_env: IsolatedRedisPgEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real ARQ worker startup hook rejects missing key and accepts valid key."""

    async def scenario() -> None:
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        with pytest.raises(WithdrawalMarkerKeyError):
            await _run_arq_worker_burst(
                redis_pg_env.redis_url,
                queue_name=redis_pg_env.queue_name,
                on_startup=worker_module.verify_worker_marker_key_startup,
            )

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        await _run_arq_worker_burst(
            redis_pg_env.redis_url,
            queue_name=redis_pg_env.queue_name,
            on_startup=worker_module.verify_worker_marker_key_startup,
        )

    asyncio.run(scenario())


def test_redis_pg_50_superseded_rows_do_not_starve_newer_pending_obligation(
    redis_pg_env: IsolatedRedisPgEnv,
) -> None:
    """Real PG16 + Redis regression for the v102 50-superseded-plus-1 probe."""
    from datetime import UTC, datetime, timedelta

    eng = redis_pg_env.engine
    now = datetime.now(UTC)
    target_job_id = ""
    with Session(eng) as s:
        for i in range(51):
            t = Tenant(slug=f"v102-sup-{i}-{uuid.uuid4().hex[:6]}", name="demo")
            s.add(t)
            s.flush()
            m = Member(
                tenant_id=t.id,
                github_id=20_000 + i,
                login=f"user{i}",
                role="owner",
            )
            s.add(m)
            s.flush()
            c = Consent(
                tenant_id=t.id,
                member_id=m.id,
                scope_item=SCOPE_INGESTION,
                consent_version=1,
                granted_at=now - timedelta(days=3),
                withdrawn_at=now - timedelta(hours=26 if i < 50 else 1),
            )
            s.add(c)
            s.flush()
            if i < 50:
                grant_consent(s, t.id, m.id, SCOPE_INGESTION)
            else:
                target_job_id = f"purge:{t.id}:{m.id}:{c.id}"
                target_m_id = m.id
        s.commit()

    assert target_job_id
    redis_pg_env.tracked_job_ids.append(target_job_id)

    async def scenario() -> None:
        r0 = await worker_module.run_pending_purge_recovery_sweep(
            {}, batch_size=50, now=now
        )
        assert r0["total_pending"] == 1
        assert r0["overdue"] == 0
        assert r0["approaching_deadline"] == 0
        assert r0["scanned"] == 1
        assert r0["skipped_regranted"] == 0
        assert r0["enqueued"] == 1

        r1 = await worker_module.run_pending_purge_recovery_sweep(
            {}, batch_size=50, now=now
        )
        assert r1["total_pending"] == 1
        assert r1["already_queued"] == 1
        assert r1["enqueued"] == 0

        await _run_arq_worker_burst(
            redis_pg_env.redis_url, queue_name=redis_pg_env.queue_name
        )

    asyncio.run(scenario())

    with Session(eng) as chk:
        target = chk.get(Member, target_m_id)
        assert target is not None and target.login.startswith("withdrawn-")
