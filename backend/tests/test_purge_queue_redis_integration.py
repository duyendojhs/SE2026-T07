"""Real Redis/ARQ integration tests for withdrawal purge queue recovery.

Opt-in and strictly isolated so ordinary application ``REDIS_URL`` data is
never read, flushed, or consumed:

    RUN_REDIS_INTEGRATION=1 TEST_REDIS_URL=redis://127.0.0.1:56379/0 \
        pytest tests/test_purge_queue_redis_integration.py

Never uses ``FLUSHDB`` or ``FLUSHALL``: every run creates a unique queue name
(``arq:queue:test:<run_id>``) and unique synthetic job IDs, passes
``queue_name`` explicitly to each test ``Worker``, and deletes only its own
tracked keys in ``finally``.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import Any

import pytest
from arq import Worker, create_pool
from arq.connections import RedisSettings
from arq.constants import (
    abort_jobs_ss,
    health_check_key_suffix,
    in_progress_key_prefix,
    job_key_prefix,
    result_key_prefix,
    retry_key_prefix,
)
from arq.jobs import deserialize_result
from arq.worker import func
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import worker
from app.auth.session import SessionData, create_session_token
from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion import queue as queue_module
from app.ingestion.queue import enqueue_member_purge, enqueue_member_purge_status
from app.models import AuditLog, Consent, Member, Tenant, WithdrawalLoginMarker

_TEST_REDIS_URL = (os.getenv("TEST_REDIS_URL") or "").strip()

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_REDIS_INTEGRATION") != "1" or not _TEST_REDIS_URL,
    reason="set RUN_REDIS_INTEGRATION=1 and dedicated TEST_REDIS_URL pointing to a disposable Redis server",
)

KEY_V1 = "synthetic-integration-marker-key-v1-32b"


def _set_auth_cookie(client: TestClient, slug: str, github_id: int, login: str) -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login=login, tenant_slug=slug, role="owner")
    )
    client.cookies.set("gpc_session", token)


def _seed_tenant_member(
    session: Session, slug: str, gh_id: int, login: str
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    t = Tenant(slug=slug, name=slug)
    session.add(t)
    session.flush()
    m = Member(
        tenant_id=t.id,
        github_id=gh_id,
        login=login,
        display_name=login.title(),
        role="owner",
        active=True,
    )
    session.add(m)
    session.flush()
    c, _ = grant_consent(session, t.id, m.id, "ingestion")
    session.commit()
    return t.id, m.id, c.id


async def _run_burst(
    pool: Any, queue_name: str, monkeypatch: pytest.MonkeyPatch
) -> Worker:
    monkeypatch.setattr(worker, "PURGE_KEY_RETRY_DEFER_SECONDS", 0)
    w = Worker(
        [worker.purge_member_job],
        redis_pool=pool,
        queue_name=queue_name,
        burst=True,
        handle_signals=False,
        poll_delay=0.05,
    )
    await w.async_run()
    return w


def _job_id(tenant_id: uuid.UUID | str, member_id: uuid.UUID | str, consent_id: uuid.UUID | str) -> str:
    return f"purge:{tenant_id}:{member_id}:{consent_id}"


async def _cleanup_owned_keys(pool: Any, queue_name: str, job_ids: set[str]) -> None:
    keys_to_delete: list[str] = [queue_name, queue_name + health_check_key_suffix]
    for jid in sorted(job_ids):
        keys_to_delete.extend(
            [
                job_key_prefix + jid,
                in_progress_key_prefix + jid,
                retry_key_prefix + jid,
                result_key_prefix + jid,
            ]
        )
        await pool.zrem(abort_jobs_ss, jid)
    if keys_to_delete:
        await pool.delete(*keys_to_delete)


def test_real_redis_arq_recovery_and_concurrency_matrix(
    client: TestClient,
    session: Session,
    engine: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_redis_url = (os.getenv("TEST_REDIS_URL") or "").strip()
    app_redis_url = (os.getenv("REDIS_URL") or "").strip()
    if app_redis_url and test_redis_url == app_redis_url:
        pytest.fail("TEST_REDIS_URL must be a dedicated test Redis endpoint distinct from REDIS_URL")

    run_id = uuid.uuid4().hex[:12]
    test_queue = f"arq:queue:test:{run_id}"
    owned_job_ids: set[str] = set()
    real_create_pool = create_pool

    async def _isolated_create_pool(
        settings_: RedisSettings | None = None, **kwargs: Any
    ) -> Any:
        kwargs.setdefault("default_queue_name", test_queue)
        return await real_create_pool(settings_, **kwargs)

    monkeypatch.setattr(queue_module, "create_pool", _isolated_create_pool)
    monkeypatch.setattr(worker, "engine", engine)
    monkeypatch.setattr(settings, "redis_url", test_redis_url)
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)

    async def _scenario() -> None:
        pool = await real_create_pool(
            RedisSettings.from_dsn(test_redis_url), default_queue_name=test_queue
        )
        try:
            # 1 & 2. Fresh enqueue, duplicate while queued, completion, repeat withdraw.
            t1, m1, c1 = _seed_tenant_member(session, f"it-fresh-{run_id}", 9401, "alice1")
            jid1 = _job_id(t1, m1, c1)
            owned_job_ids.add(jid1)
            _set_auth_cookie(client, f"it-fresh-{run_id}", 9401, "alice1")
            r1 = client.post(f"/api/v1/tenants/it-fresh-{run_id}/me/consents/a/withdraw")
            assert r1.status_code == 200 and r1.json()["purge"] == "scheduled"
            assert await pool.zcard(test_queue) == 1
            assert await pool.zscore(test_queue, jid1) is not None
            r1_dup = client.post(f"/api/v1/tenants/it-fresh-{run_id}/me/consents/a/withdraw")
            assert r1_dup.status_code == 200 and r1_dup.json()["purge"] == "scheduled"
            assert r1_dup.json()["changed"] is False
            assert await pool.zcard(test_queue) == 1
            w1 = await _run_burst(pool, test_queue, monkeypatch)
            assert w1.jobs_complete == 1 and w1.jobs_failed == 0
            r1_done = client.post(f"/api/v1/tenants/it-fresh-{run_id}/me/consents/a/withdraw")
            assert r1_done.status_code == 200 and r1_done.json()["purge"] == "already_purged"

            # 3. Live running worker in_progress duplicate request.
            t3, m3, c3 = _seed_tenant_member(session, f"it-live-{run_id}", 9403, "alice3")
            owned_job_ids.add(_job_id(t3, m3, c3))
            _set_auth_cookie(client, f"it-live-{run_id}", 9403, "alice3")
            assert (
                client.post(f"/api/v1/tenants/it-live-{run_id}/me/consents/a/withdraw").json()[
                    "purge"
                ]
                == "scheduled"
            )
            started = asyncio.Event()
            release = asyncio.Event()

            async def _gated_purge(ctx: dict[str, Any], *args: str) -> dict[str, Any]:
                started.set()
                await asyncio.wait_for(release.wait(), 10)
                return await worker.purge_member_job(ctx, *args)

            w_live = Worker(
                [func(_gated_purge, name="purge_member_job")],
                redis_pool=pool,
                queue_name=test_queue,
                burst=True,
                handle_signals=False,
                poll_delay=0.05,
            )
            w_task = asyncio.create_task(w_live.async_run())
            await asyncio.wait_for(started.wait(), 5)
            assert await enqueue_member_purge_status(str(t3), str(m3), str(c3)) == "already_in_progress"
            r3_dup = client.post(f"/api/v1/tenants/it-live-{run_id}/me/consents/a/withdraw")
            assert r3_dup.status_code == 200 and r3_dup.json()["purge"] == "scheduled"
            assert r3_dup.json()["changed"] is False
            release.set()
            await w_task
            assert w_live.jobs_complete == 1 and w_live.jobs_failed == 0

            # 4 & 5. Exhausted retries -> honest 503 -> restore -> CAS recovery -> purge.
            t4, m4, c4 = _seed_tenant_member(session, f"it-fail-{run_id}", 9404, "alice4")
            jid4 = _job_id(t4, m4, c4)
            owned_job_ids.add(jid4)
            _set_auth_cookie(client, f"it-fail-{run_id}", 9404, "alice4")
            monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
            assert (
                client.post(f"/api/v1/tenants/it-fail-{run_id}/me/consents/a/withdraw").status_code
                == 200
            )
            w4 = await _run_burst(pool, test_queue, monkeypatch)
            assert w4.jobs_retried == 5 and w4.jobs_failed == 1
            assert await pool.ttl(result_key_prefix + jid4) > 0
            r4_still = client.post(f"/api/v1/tenants/it-fail-{run_id}/me/consents/a/withdraw")
            assert r4_still.status_code == 503 and r4_still.json()["purge"] == "pending_unavailable"
            assert await pool.zcard(test_queue) == 0

            monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
            r5 = client.post(f"/api/v1/tenants/it-fail-{run_id}/me/consents/a/withdraw")
            assert r5.status_code == 200 and r5.json()["purge"] == "scheduled"
            assert await pool.zcard(test_queue) == 1
            w5 = await _run_burst(pool, test_queue, monkeypatch)
            assert w5.jobs_complete == 1 and w5.jobs_failed == 0
            raw5 = await pool.get(result_key_prefix + jid4)
            assert raw5 is not None and deserialize_result(raw5).success is True

            # 6. Concurrent recovery produces exactly one job; success result preserved.
            t6, m6, c6 = _seed_tenant_member(session, f"it-race-{run_id}", 9406, "alice6")
            jid6 = _job_id(t6, m6, c6)
            owned_job_ids.add(jid6)
            withdraw_consent(session, t6, m6, "ingestion")
            session.commit()
            monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
            assert await enqueue_member_purge(str(t6), str(m6), str(c6)) is True
            w6_fail = await _run_burst(pool, test_queue, monkeypatch)
            assert w6_fail.jobs_failed == 1
            monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", KEY_V1)
            race_results = await asyncio.gather(
                enqueue_member_purge_status(str(t6), str(m6), str(c6), allow_failed_recovery=True),
                enqueue_member_purge_status(str(t6), str(m6), str(c6), allow_failed_recovery=True),
                enqueue_member_purge_status(str(t6), str(m6), str(c6), allow_failed_recovery=True),
            )
            assert race_results.count("enqueued") == 1, race_results
            assert all(
                r in {"enqueued", "already_queued", "already_in_progress", "terminal_complete"}
                for r in race_results
            ), race_results
            assert await pool.zcard(test_queue) == 1
            w6_ok = await _run_burst(pool, test_queue, monkeypatch)
            assert w6_ok.jobs_complete == 1
            raw6_before = await pool.get(result_key_prefix + jid6)
            assert (
                await enqueue_member_purge_status(
                    str(t6), str(m6), str(c6), allow_failed_recovery=True
                )
                == "terminal_complete"
            )
            assert await pool.get(result_key_prefix + jid6) == raw6_before

            # 7. Re-grant before delayed retry preserves active grant and member login.
            t7, m7, c7 = _seed_tenant_member(session, f"it-regrant-{run_id}", 9407, "alice7")
            owned_job_ids.add(_job_id(t7, m7, c7))
            _set_auth_cookie(client, f"it-regrant-{run_id}", 9407, "alice7")
            assert (
                client.post(
                    f"/api/v1/tenants/it-regrant-{run_id}/me/consents/a/withdraw"
                ).json()["purge"]
                == "scheduled"
            )
            with Session(engine) as s:
                grant_consent(s, t7, m7, "ingestion")
                s.commit()
            w7 = await _run_burst(pool, test_queue, monkeypatch)
            assert w7.jobs_complete == 1
            with Session(engine) as s:
                assert s.exec(select(Consent).where(Consent.id == c7)).one().purged_at is None
                m7_row = s.exec(select(Member).where(Member.id == m7)).one()
                assert m7_row.login == "alice7" and m7_row.active is True
                assert (
                    len(
                        s.exec(
                            select(AuditLog).where(
                                AuditLog.tenant_id == t7,
                                AuditLog.action == "member.personal_data_purged",
                            )
                        ).all()
                    )
                    == 0
                )
                assert (
                    len(
                        s.exec(
                            select(WithdrawalLoginMarker).where(
                                WithdrawalLoginMarker.tenant_id == t7
                            )
                        ).all()
                    )
                    == 0
                )

            # 8. Orphaned job key (unique per run) returns unavailable cleanly.
            to_id, mo_id, co_id = f"to-{run_id}", f"mo-{run_id}", f"co-{run_id}"
            orphan_jid = _job_id(to_id, mo_id, co_id)
            owned_job_ids.add(orphan_jid)
            await pool.psetex(job_key_prefix + orphan_jid, 30_000, b"orphan")
            assert await enqueue_member_purge_status(to_id, mo_id, co_id) == "unavailable"

            # 9. Exact audit and marker invariants across completed cycles.
            with Session(engine) as s:
                for tid in (t1, t3, t4, t6):
                    assert (
                        len(
                            s.exec(
                                select(AuditLog).where(
                                    AuditLog.tenant_id == tid,
                                    AuditLog.action == "member.personal_data_purged",
                                )
                            ).all()
                        )
                        == 1
                    )
                    assert (
                        len(
                            s.exec(
                                select(WithdrawalLoginMarker).where(
                                    WithdrawalLoginMarker.tenant_id == tid
                                )
                            ).all()
                        )
                        == 1
                    )
        finally:
            await _cleanup_owned_keys(pool, test_queue, owned_job_ids)
            await pool.aclose()

        # Redis unavailable -> inline fallback (200 completed with key, 503 without key).
        monkeypatch.setattr(settings, "redis_url", "redis://127.0.0.1:1/0")
        _t8, _m8, _c8 = _seed_tenant_member(session, f"it-down-ok-{run_id}", 9408, "alice8")
        _set_auth_cookie(client, f"it-down-ok-{run_id}", 9408, "alice8")
        r8 = client.post(f"/api/v1/tenants/it-down-ok-{run_id}/me/consents/a/withdraw")
        assert r8.status_code == 200 and r8.json()["purge"] == "completed"

        monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
        _t9, _m9, _c9 = _seed_tenant_member(session, f"it-down-miss-{run_id}", 9409, "alice9")
        _set_auth_cookie(client, f"it-down-miss-{run_id}", 9409, "alice9")
        r9 = client.post(f"/api/v1/tenants/it-down-miss-{run_id}/me/consents/a/withdraw")
        assert r9.status_code == 503 and r9.json()["purge"] == "pending_unavailable"

    asyncio.run(_scenario())
