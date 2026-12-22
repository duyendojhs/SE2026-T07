"""Real Redis + PostgreSQL integration tests for purge recovery (#177).

Requires loopback ``REDIS_URL`` and reachable PostgreSQL ``DATABASE_URL`` (with
``CREATEDB`` privilege). Creates an isolated disposable PostgreSQL database per
test and cleans up only the Redis job keys created by each test (never calls
``FLUSHDB`` or ``FLUSHALL``). Skips cleanly when either service is unavailable.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
import redis
from alembic.config import Config
from arq.connections import RedisSettings
from arq.constants import (
    in_progress_key_prefix,
    job_key_prefix,
    result_key_prefix,
    retry_key_prefix,
)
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


def _require_loopback_redis_url() -> str:
    redis_url = os.environ.get("REDIS_URL") or settings.redis_url
    parsed = urlparse(redis_url)
    if parsed.scheme not in {"redis", "rediss"} or parsed.hostname not in _LOOPBACK_HOSTS:
        pytest.skip("Loopback REDIS_URL is required for real Redis integration tests")
    client = redis.Redis.from_url(
        redis_url, socket_connect_timeout=0.5, socket_timeout=1.0
    )
    try:
        client.ping()
    except (redis.RedisError, OSError):
        pytest.skip("Real Redis instance is not reachable")
    finally:
        client.close()
    return redis_url


def _cleanup_redis_job_keys(redis_url: str, job_ids: list[str]) -> None:
    if not job_ids:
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
        if keys:
            client.delete(*keys)
        client.zrem("arq:queue", *job_ids)
    finally:
        client.close()


@pytest.fixture
def redis_pg_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[tuple[str, Engine, list[str]], None, None]:
    redis_url = _require_loopback_redis_url()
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
    created = False
    eng: Engine | None = None
    tracked_job_ids: list[str] = []

    admin = create_engine(parent_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
            created = True
    finally:
        admin.dispose()

    try:
        monkeypatch.setattr(settings, "database_url", isolated_url)
        monkeypatch.setenv("DATABASE_URL", isolated_url)
        monkeypatch.setattr(settings, "redis_url", redis_url)
        monkeypatch.setattr(settings, "audit_checkpoint_path", str(tmp_path))
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        monkeypatch.setattr(settings, "withdrawal_marker_key_id", MARKER_KEY_ID)
        monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)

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
        yield redis_url, eng, tracked_job_ids
    finally:
        _cleanup_redis_job_keys(redis_url, tracked_job_ids)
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
    redis_url: str, *, on_startup: Any = None, max_tries: int = 1
) -> None:
    worker = Worker(
        [func(worker_module.purge_member_job, name="purge_member_job", max_tries=max_tries)],
        redis_settings=RedisSettings.from_dsn(redis_url),
        on_startup=on_startup,
        burst=True,
        poll_delay=0.03,
        handle_signals=False,
    )
    await worker.async_run()
    await worker.pool.aclose()


def test_redis_pg_terminal_failure_recovery_and_concurrent_requests(
    redis_pg_env: tuple[str, Engine, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real Redis CAS + real ARQ purge worker + isolated PG16 end-to-end."""
    redis_url, eng, tracked = redis_pg_env
    t_id, m_id, c_id = _seed_withdrawn_member(
        eng, slug="rpg-cas", github_id=9501, login="alice"
    )
    args = (str(t_id), str(m_id), str(c_id))
    tracked.append(f"purge:{':'.join(args)}")

    async def scenario() -> None:
        first = await enqueue_member_purge_status(*args)
        dup = await enqueue_member_purge_status(*args)
        assert first == "enqueued"
        assert dup == "already_queued"

        # Simulate real worker failure due to missing marker key.
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        await _run_arq_worker_burst(redis_url)

        after_fail = await enqueue_member_purge_status(*args)
        assert after_fail == "terminal_failed"

        with Session(eng) as chk:
            m_mid = chk.get(Member, m_id)
            c_mid = chk.get(Consent, c_id)
            assert m_mid is not None and m_mid.login == "alice" and m_mid.active is True
            assert c_mid is not None and c_mid.purged_at is None
            assert chk.exec(select(WithdrawalLoginMarker)).all() == []

        # Recovery sweep stays paused while key is unavailable.
        paused = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert paused["marker_key_ready"] is False
        assert paused["pending_unavailable"] == 1
        assert await enqueue_member_purge_status(*args) == "terminal_failed"

        # Restore key and fire two concurrent CAS recovery requests.
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        results = await asyncio.gather(
            enqueue_member_purge_status(*args, allow_failed_recovery=True),
            enqueue_member_purge_status(*args, allow_failed_recovery=True),
        )
        assert sorted(results) == ["already_queued", "enqueued"]

        await _run_arq_worker_burst(redis_url)
        assert await enqueue_member_purge_status(*args) == "terminal_complete"

        # Duplicate recovery after completion is an exact no-op.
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
    redis_pg_env: tuple[str, Engine, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Periodic recovery sweep heals a real terminal Redis failure end-to-end."""
    redis_url, eng, tracked = redis_pg_env
    t_id, m_id, c_id = _seed_withdrawn_member(
        eng, slug="rpg-sweep", github_id=9502, login="bob"
    )
    args = (str(t_id), str(m_id), str(c_id))
    tracked.append(f"purge:{':'.join(args)}")

    async def scenario() -> None:
        assert await enqueue_member_purge_status(*args) == "enqueued"
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        await _run_arq_worker_burst(redis_url)
        assert await enqueue_member_purge_status(*args) == "terminal_failed"

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        # Respect cooldown first.
        cooling = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=300
        )
        assert cooling["enqueued"] == 0
        assert cooling["pending_unavailable"] == 1

        # Once eligible, recovery sweep enqueues exactly once.
        res1 = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert res1["enqueued"] == 1
        res2 = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert res2["already_queued"] == 1
        assert res2["enqueued"] == 0

        await _run_arq_worker_burst(redis_url)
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
    redis_pg_env: tuple[str, Engine, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit re-grant prevents recovery sweep from re-enqueuing or purging."""
    redis_url, eng, tracked = redis_pg_env
    t_id, m_id, c_id = _seed_withdrawn_member(
        eng, slug="rpg-regrant", github_id=9503, login="carol"
    )
    args = (str(t_id), str(m_id), str(c_id))
    tracked.append(f"purge:{':'.join(args)}")

    async def scenario() -> None:
        assert await enqueue_member_purge_status(*args) == "enqueued"
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        await _run_arq_worker_burst(redis_url)
        assert await enqueue_member_purge_status(*args) == "terminal_failed"

        # Member explicitly re-grants before recovery executes.
        with Session(eng) as s:
            grant_consent(s, t_id, m_id, SCOPE_INGESTION)
            s.commit()

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        res = await worker_module.run_pending_purge_recovery_sweep(
            {}, min_failed_age_seconds=0
        )
        assert res["skipped_regranted"] == 1
        assert res["enqueued"] == 0
        # Failed job was NOT replaced in Redis.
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
    redis_pg_env: tuple[str, Engine, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real ARQ worker startup hook rejects missing key and accepts valid key."""
    redis_url, _eng, _tracked = redis_pg_env

    async def scenario() -> None:
        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        with pytest.raises(WithdrawalMarkerKeyError):
            await _run_arq_worker_burst(
                redis_url, on_startup=worker_module.verify_worker_marker_key_startup
            )

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", MARKER_SECRET)
        await _run_arq_worker_burst(
            redis_url, on_startup=worker_module.verify_worker_marker_key_startup
        )

    asyncio.run(scenario())
