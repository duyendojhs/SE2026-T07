"""Tests for deterministic purge job recovery without revoking re-grants (#177)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Self

import pytest
from arq.constants import (
    in_progress_key_prefix,
    job_key_prefix,
    result_key_prefix,
)
from arq.jobs import serialize_result
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app import worker as worker_module
from app.auth.session import SessionData, create_session_token
from app.consents.service import (
    SCOPE_INGESTION,
    SCOPE_PULSE,
    grant_consent,
    withdraw_consent,
)
from app.core.config import settings
from app.ingestion import queue as queue_module
from app.ingestion.privacy import WithdrawalMarkerKeyError
from app.ingestion.queue import (
    PurgeJobTerminalError,
    enqueue_member_purge,
    enqueue_member_purge_status,
)
from app.models import (
    AuditLog,
    Consent,
    Member,
    PulseResponse,
    Tenant,
    WithdrawalLoginMarker,
)


class _FakePipeline:
    def __init__(self, redis: _FakeArqRedis) -> None:
        self._redis = redis
        self._ops: list[Any] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def get(self, key: str) -> None:
        self._ops.append(lambda: self._redis.kv.get(key))

    def exists(self, key: str) -> None:
        self._ops.append(lambda: 1 if key in self._redis.kv else 0)

    def zscore(self, queue_name: str, job_id: str) -> None:
        self._ops.append(lambda: self._redis.queues.get(queue_name, {}).get(job_id))

    async def execute(self) -> list[Any]:
        return [op() for op in self._ops]


class _FakeArqRedis:
    """Minimal in-memory ArqRedis double implementing the Lua CAS contract."""

    def __init__(self) -> None:
        self.default_queue_name = "arq:queue"
        self.expires_extra_ms = 86_400_000
        self.job_serializer = None
        self.job_deserializer = None
        self.kv: dict[str, bytes] = {}
        self.queues: dict[str, dict[str, float]] = {"arq:queue": {}}
        self.enqueue_calls: list[tuple[str, tuple[Any, ...], str]] = []
        self.before_eval_hook: Any = None

    async def enqueue_job(
        self, function: str, *args: Any, _job_id: str, **kwargs: Any
    ) -> object | None:
        self.enqueue_calls.append((function, args, _job_id))
        if (
            (job_key_prefix + _job_id) in self.kv
            or (result_key_prefix + _job_id) in self.kv
            or (in_progress_key_prefix + _job_id) in self.kv
            or _job_id in self.queues[self.default_queue_name]
        ):
            return None
        self.kv[job_key_prefix + _job_id] = b"job"
        self.queues[self.default_queue_name][_job_id] = 1.0
        return object()

    def pipeline(self, *, transaction: bool = True) -> _FakePipeline:
        return _FakePipeline(self)

    async def eval(
        self,
        _script: str,
        _numkeys: int,
        result_key: str,
        job_key: str,
        in_progress_key: str,
        retry_key: str,
        queue_name: str,
        expected_raw: bytes,
        job_id: str,
        _expires_ms: int,
        enqueue_ms: int,
        job_bytes: bytes,
    ) -> int:
        if self.before_eval_hook is not None:
            self.before_eval_hook()
        if self.kv.get(result_key) != expected_raw:
            return 0
        if job_key in self.kv or in_progress_key in self.kv:
            return 0
        if job_id in self.queues.get(queue_name, {}):
            return 0
        self.kv.pop(result_key, None)
        self.kv.pop(retry_key, None)
        self.kv[job_key] = job_bytes
        self.queues.setdefault(queue_name, {})[job_id] = float(enqueue_ms)
        return 1

    async def close(self) -> None:
        return None


def _make_result(
    *,
    function: str = "purge_member_job",
    args: tuple[str, ...],
    success: bool,
    result: Any,
    finished_ms: int | None = None,
) -> bytes:
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    done_ms = now_ms if finished_ms is None else finished_ms
    data = serialize_result(
        function=function,
        args=args,
        kwargs={},
        job_try=1,
        enqueue_time_ms=done_ms - 2000,
        success=success,
        result=result,
        start_ms=done_ms - 1000,
        finished_ms=done_ms,
        ref="test",
        queue_name="arq:queue",
        job_id=f"purge:{':'.join(args)}",
    )
    assert data is not None
    return data


def _seed_withdrawn_member(
    session: Session, *, slug: str = "rec-t", github_id: int = 501, login: str = "alice"
) -> tuple[Tenant, Member, Consent]:
    tenant = Tenant(slug=slug, name=slug.upper())
    session.add(tenant)
    session.flush()
    member = Member(tenant_id=tenant.id, github_id=github_id, login=login, role="owner")
    session.add(member)
    session.flush()
    grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    withdrawn, _ = withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    assert withdrawn is not None
    session.commit()
    return tenant, member, withdrawn


def _login(client: TestClient, github_id: int, slug: str, role: str = "owner") -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login="user", tenant_slug=slug, role=role)
    )
    client.cookies.set(settings.session_cookie_name, token)


def test_queue_distinguishes_all_job_states_and_never_fakes_scheduled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeArqRedis()

    async def fake_pool(_settings: Any) -> _FakeArqRedis:
        return fake

    monkeypatch.setattr(queue_module, "create_pool", fake_pool)

    tid, mid, cid = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    job_id = f"purge:{tid}:{mid}:{cid}"
    target = (tid, mid, cid)

    # Fresh enqueue.
    assert asyncio.run(enqueue_member_purge_status(*target)) == "enqueued"
    # Already queued duplicate.
    assert asyncio.run(enqueue_member_purge_status(*target)) == "already_queued"

    # Running job.
    fake.queues["arq:queue"].clear()
    fake.kv.clear()
    fake.kv[in_progress_key_prefix + job_id] = b"1"
    assert asyncio.run(enqueue_member_purge_status(*target)) == "already_in_progress"

    # Orphaned job key without queue score or result -> unavailable (NOT scheduled!).
    fake.kv.clear()
    fake.kv[job_key_prefix + job_id] = b"orphan"
    assert asyncio.run(enqueue_member_purge_status(*target)) == "unavailable"
    assert asyncio.run(enqueue_member_purge(*target)) is False

    # Corrupt result bytes -> terminal_failed.
    fake.kv.clear()
    fake.kv[result_key_prefix + job_id] = b"corrupt"
    assert (
        asyncio.run(enqueue_member_purge_status(*target, allow_failed_recovery=True))
        == "terminal_failed"
    )

    # Wrong function name -> terminal_failed even with recovery enabled.
    fake.kv[result_key_prefix + job_id] = _make_result(
        function="other_job", args=target, success=False, result=RuntimeError("bad")
    )
    assert (
        asyncio.run(enqueue_member_purge_status(*target, allow_failed_recovery=True))
        == "terminal_failed"
    )

    # Wrong target args (mismatched consent id) -> terminal_failed.
    wrong_target = (tid, mid, str(uuid.uuid4()))
    fake.kv[result_key_prefix + job_id] = _make_result(
        args=wrong_target, success=True, result={"status": "purged"}
    )
    assert (
        asyncio.run(enqueue_member_purge_status(*target, allow_failed_recovery=True))
        == "terminal_failed"
    )

    # Verified terminal failed result: blocked without recovery, replaced via CAS with recovery.
    failed_bytes = _make_result(
        args=target, success=False, result=RuntimeError("transient")
    )
    fake.kv[result_key_prefix + job_id] = failed_bytes
    assert (
        asyncio.run(enqueue_member_purge_status(*target, allow_failed_recovery=False))
        == "terminal_failed"
    )
    assert (
        asyncio.run(enqueue_member_purge_status(*target, allow_failed_recovery=True))
        == "enqueued"
    )
    assert result_key_prefix + job_id not in fake.kv
    assert job_id in fake.queues["arq:queue"]

    # Verified terminal complete -> raises PurgeJobTerminalError("terminal_complete").
    fake.queues["arq:queue"].clear()
    fake.kv.clear()
    fake.kv[result_key_prefix + job_id] = _make_result(
        args=target, success=True, result={"status": "purged"}
    )
    with pytest.raises(PurgeJobTerminalError) as exc_info:
        asyncio.run(enqueue_member_purge(*target))
    assert exc_info.value.status == "terminal_complete"


def test_queue_cas_race_re_inspects_transitioned_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeArqRedis()

    async def fake_pool(_settings: Any) -> _FakeArqRedis:
        return fake

    monkeypatch.setattr(queue_module, "create_pool", fake_pool)
    tid, mid, cid = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    job_id = f"purge:{tid}:{mid}:{cid}"
    target = (tid, mid, cid)

    fake.kv[result_key_prefix + job_id] = _make_result(
        args=target, success=False, result=RuntimeError("old")
    )

    def concurrent_start() -> None:
        fake.kv.pop(result_key_prefix + job_id, None)
        fake.kv[in_progress_key_prefix + job_id] = b"1"

    fake.before_eval_hook = concurrent_start
    assert (
        asyncio.run(enqueue_member_purge_status(*target, allow_failed_recovery=True))
        == "already_in_progress"
    )


def test_recover_pending_member_purge_respects_consent_binding_and_regrant(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _FakeArqRedis()

    async def fake_pool(_settings: Any) -> _FakeArqRedis:
        return fake

    monkeypatch.setattr(queue_module, "create_pool", fake_pool)
    tenant, member, withdrawn = _seed_withdrawn_member(session)
    other_tenant = Tenant(slug="other-t", name="OTHER")
    session.add(other_tenant)
    session.commit()
    target = (str(tenant.id), str(member.id), str(withdrawn.id))
    job_id = f"purge:{tenant.id}:{member.id}:{withdrawn.id}"

    # Wrong tenant never recovers or mutates.
    assert (
        asyncio.run(
            worker_module.recover_pending_member_purge(
                session,
                tenant_id=other_tenant.id,
                member_id=member.id,
                withdrawn_consent_id=withdrawn.id,
            )
        )
        == "not_found"
    )

    # Failed terminal result recovers cleanly once via CAS.
    fake.kv[result_key_prefix + job_id] = _make_result(
        args=target, success=False, result=RuntimeError("worker crash")
    )
    assert (
        asyncio.run(
            worker_module.recover_pending_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=member.id,
                withdrawn_consent_id=withdrawn.id,
            )
        )
        == "enqueued"
    )
    assert fake.kv.get(result_key_prefix + job_id) is None

    # Terminal complete with pending DB row never claims completed/scheduled.
    fake.queues["arq:queue"].clear()
    fake.kv.clear()
    fake.kv[result_key_prefix + job_id] = _make_result(
        args=target, success=True, result={"status": "purged"}
    )
    assert (
        asyncio.run(
            worker_module.recover_pending_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=member.id,
                withdrawn_consent_id=withdrawn.id,
            )
        )
        == "pending_unavailable"
    )

    # Redis unavailable -> inline purge completes cleanly once (1 marker, 1 audit).
    async def redis_down(_settings: Any) -> Any:
        raise ConnectionError("redis down")

    monkeypatch.setattr(queue_module, "create_pool", redis_down)
    assert (
        asyncio.run(
            worker_module.recover_pending_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=member.id,
                withdrawn_consent_id=withdrawn.id,
            )
        )
        == "completed"
    )
    assert (
        asyncio.run(
            worker_module.recover_pending_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=member.id,
                withdrawn_consent_id=withdrawn.id,
            )
        )
        == "already_purged"
    )
    assert len(session.exec(select(WithdrawalLoginMarker)).all()) == 1
    assert (
        len(
            session.exec(
                select(AuditLog).where(AuditLog.action == "member.personal_data_purged")
            ).all()
        )
        == 1
    )

    # Re-grant after purge -> recovery MUST return skipped_regranted and keep grant active!
    grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    session.commit()
    assert (
        asyncio.run(
            worker_module.recover_pending_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=member.id,
                withdrawn_consent_id=withdrawn.id,
            )
        )
        == "skipped_regranted"
    )
    active = session.exec(
        select(Consent).where(
            Consent.member_id == member.id,
            Consent.scope_item == SCOPE_INGESTION,
            Consent.withdrawn_at == None,
        )
    ).all()
    assert len(active) == 1


def test_ordinary_withdraw_endpoint_never_replays_retry_or_revokes_regrant(
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, member, withdrawn = _seed_withdrawn_member(
        session, slug="no-replay", github_id=601, login="alice"
    )
    _login(client, 601, tenant.slug)

    calls: list[tuple[str, str, str]] = []

    async def spy_enqueue(tid: str, mid: str, cid: str) -> bool:
        calls.append((tid, mid, cid))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", spy_enqueue)

    # Repeating POST withdraw when already withdrawn (changed=False) must NOT enqueue purge.
    resp = client.post(f"/api/v1/tenants/{tenant.slug}/me/consents/a/withdraw")
    assert resp.status_code == 200
    body = resp.json()
    assert body["changed"] is False
    assert "purge" not in body
    assert calls == []

    # Terminal complete error on a fresh withdrawal keeps HTTP 200 contract.
    grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    session.commit()

    async def raise_terminal(_tid: str, _mid: str, _cid: str) -> bool:
        raise PurgeJobTerminalError("terminal_complete")

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", raise_terminal)
    resp2 = client.post(f"/api/v1/tenants/{tenant.slug}/me/consents/a/withdraw")
    assert resp2.status_code == 200
    assert resp2.json()["purge"] == "pending_unavailable"
    assert withdrawn.id is not None


def test_worker_propagates_key_error_preserves_pulse_and_24h_cron_backstop(
    client: TestClient,
    session: Session,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, member, withdrawn = _seed_withdrawn_member(
        session, slug="cron-b4", github_id=701, login="alice"
    )
    monkeypatch.setattr(worker_module, "engine", engine)

    # Worker job fails loudly on missing marker key instead of returning fake success.
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
    with pytest.raises(WithdrawalMarkerKeyError):
        asyncio.run(
            worker_module.purge_member_job(
                {}, str(tenant.id), str(member.id), str(withdrawn.id)
            )
        )

    # Cron backstop is registered daily at 03:17 (<= 24h duty) and completes purge once key is restored.
    cron_jobs = list(worker_module.WorkerSettings.cron_jobs)
    assert any(
        job.coroutine is worker_module.run_retention_job and job.hour == 3 and job.minute == 17
        for job in cron_jobs
    )
    monkeypatch.setattr(
        settings,
        "withdrawal_marker_hmac_secret",
        "test-only-withdrawal-marker-hmac-secret-32b",
    )
    counts = asyncio.run(worker_module.run_retention_job({}))
    assert counts["members_purged"] == 1
    assert len(session.exec(select(WithdrawalLoginMarker)).all()) == 1

    # Pulse withdrawal remains intact and deletes responses inline.
    bob = Member(tenant_id=tenant.id, github_id=702, login="bob", role="member")
    session.add(bob)
    session.flush()
    grant_consent(session, tenant.id, bob.id, SCOPE_PULSE)
    session.commit()
    _login(client, 702, tenant.slug, role="member")
    week_monday = (datetime.now(UTC).date() - timedelta(days=datetime.now(UTC).weekday()))
    submit = client.post(
        f"/api/v1/tenants/{tenant.slug}/pulse/responses",
        json={"week_start": week_monday.isoformat(), "satisfaction": 4, "learning": 5, "support": 4},
    )
    assert submit.status_code == 201
    assert len(session.exec(select(PulseResponse)).all()) == 1

    w_pulse = client.post(f"/api/v1/tenants/{tenant.slug}/me/consents/d/withdraw")
    assert w_pulse.status_code == 200
    assert w_pulse.json()["pulse_rows_deleted"] == 1
    assert session.exec(select(PulseResponse)).all() == []
    assert isinstance(week_monday, date)


def test_recovery_cron_registered_every_15_minutes_unique() -> None:
    assert (
        worker_module.run_pending_purge_recovery_sweep
        in worker_module.WorkerSettings.functions
    )
    matches = [
        job
        for job in worker_module.WorkerSettings.cron_jobs
        if job.coroutine is worker_module.run_pending_purge_recovery_sweep
    ]
    assert len(matches) == 1
    cron_job = matches[0]
    assert cron_job.minute == {0, 15, 30, 45}
    assert cron_job.unique is True


def test_recovery_sweep_recovers_failed_job_with_cooldown_and_no_queue_growth(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, member, withdrawn = _seed_withdrawn_member(
        session, slug="r2-fail", github_id=801, login="alice"
    )
    monkeypatch.setattr(worker_module, "engine", engine)
    fake = _FakeArqRedis()

    async def fake_pool(_settings: Any) -> _FakeArqRedis:
        return fake

    monkeypatch.setattr(queue_module, "create_pool", fake_pool)
    job_id = f"purge:{tenant.id}:{member.id}:{withdrawn.id}"
    recent_fail = _make_result(
        args=(str(tenant.id), str(member.id), str(withdrawn.id)),
        success=False,
        result=RuntimeError("transient"),
        finished_ms=int((datetime.now(UTC) - timedelta(seconds=30)).timestamp() * 1000),
    )
    fake.kv[result_key_prefix + job_id] = recent_fail

    # Cooldown prevents immediate retry storms.
    during_cooldown = asyncio.run(
        worker_module.run_pending_purge_recovery_sweep({})
    )
    assert during_cooldown["scanned"] == 1
    assert during_cooldown["enqueued"] == 0
    assert during_cooldown["pending_unavailable"] == 1
    assert fake.queues["arq:queue"] == {}

    # Once failure age exceeds cooldown, CAS replaces the failed result exactly once.
    old_fail = _make_result(
        args=(str(tenant.id), str(member.id), str(withdrawn.id)),
        success=False,
        result=RuntimeError("transient"),
        finished_ms=int((datetime.now(UTC) - timedelta(seconds=600)).timestamp() * 1000),
    )
    fake.kv[result_key_prefix + job_id] = old_fail
    recovered = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert recovered["enqueued"] == 1
    assert recovered["pending_unavailable"] == 0
    assert list(fake.queues["arq:queue"]) == [job_id]

    # A second sweep while queued does not duplicate the queue entry.
    second = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert second["already_queued"] == 1
    assert second["enqueued"] == 0
    assert list(fake.queues["arq:queue"]) == [job_id]


def test_recovery_sweep_inline_fallback_when_redis_unavailable(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, member, withdrawn = _seed_withdrawn_member(
        session, slug="r2-redis-down", github_id=802, login="alice"
    )
    monkeypatch.setattr(worker_module, "engine", engine)

    async def boom_pool(_settings: Any) -> Any:
        raise ConnectionError("redis temporarily unreachable")

    monkeypatch.setattr(queue_module, "create_pool", boom_pool)
    first = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert first["scanned"] == 1
    assert first["completed_inline"] == 1
    assert first["errors"] == 0

    session.expire_all()
    m_after = session.get(Member, member.id)
    c_after = session.get(Consent, withdrawn.id)
    assert m_after is not None and m_after.login.startswith("withdrawn-")
    assert c_after is not None and c_after.purged_at is not None
    assert len(session.exec(select(WithdrawalLoginMarker)).all()) == 1
    assert (
        len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
        )
        == 1
    )

    # Subsequent sweep finds no remaining pending obligations.
    second = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert second["total_pending"] == 0
    assert second["scanned"] == 0


def test_recovery_sweep_skips_while_marker_key_missing_and_recovers_after_restore(
    session: Session,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tenant, member, withdrawn = _seed_withdrawn_member(
        session, slug="r2-key-restore", github_id=803, login="alice"
    )
    monkeypatch.setattr(worker_module, "engine", engine)
    pool_called = {"n": 0}

    async def spy_pool(_settings: Any) -> Any:
        pool_called["n"] += 1
        raise ConnectionError("redis down")

    monkeypatch.setattr(queue_module, "create_pool", spy_pool)
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
    with caplog.at_level("ERROR", logger="app.worker"):
        paused = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert paused["marker_key_ready"] is False
    assert paused["pending_unavailable"] == 1
    assert paused["completed_inline"] == 0
    assert pool_called["n"] == 0
    assert "marker key unavailable" in caplog.text
    assert "alice" not in caplog.text

    session.expire_all()
    c_mid = session.get(Consent, withdrawn.id)
    m_mid = session.get(Member, member.id)
    assert c_mid is not None and c_mid.withdrawn_at is not None and c_mid.purged_at is None
    assert m_mid is not None and m_mid.login == "alice"

    # Once the marker key is restored, the next sweep completes the purge.
    monkeypatch.setattr(
        settings,
        "withdrawal_marker_hmac_secret",
        "test-only-withdrawal-marker-hmac-secret-32b",
    )
    restored = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert restored["marker_key_ready"] is True
    assert restored["completed_inline"] == 1
    session.expire_all()
    m_end = session.get(Member, member.id)
    assert m_end is not None and m_end.login.startswith("withdrawn-")
    assert len(session.exec(select(WithdrawalLoginMarker)).all()) == 1
    assert (
        len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
        )
        == 1
    )


def test_recovery_sweep_before_daily_retention_and_deadline_observability(
    session: Session,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    now = datetime.now(UTC)
    t1, m1, c1 = _seed_withdrawn_member(
        session, slug="r2-sla-warn", github_id=804, login="warnuser"
    )
    _t2, _m2, c2 = _seed_withdrawn_member(
        session, slug="r2-sla-over", github_id=805, login="overuser"
    )
    c1_row = session.get(Consent, c1.id)
    c2_row = session.get(Consent, c2.id)
    assert c1_row is not None and c2_row is not None
    c1_row.withdrawn_at = now - timedelta(hours=19)
    c2_row.withdrawn_at = now - timedelta(hours=25)
    session.add_all([c1_row, c2_row])
    session.commit()
    monkeypatch.setattr(worker_module, "engine", engine)

    # Simulate failure right before the daily retention sweep: marker key missing.
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
    with caplog.at_level("WARNING", logger="app.worker"):
        obs = asyncio.run(
            worker_module.run_pending_purge_recovery_sweep(
                {}, batch_size=1, now=now
            )
        )
    # Aggregate deadline counts cover ALL pending obligations even beyond batch_size.
    assert obs["total_pending"] == 2
    assert obs["scanned"] == 1
    assert obs["approaching_deadline"] == 1
    assert obs["overdue"] == 1
    assert "warnuser" not in caplog.text
    assert "overuser" not in caplog.text

    # Restoring key lets the 15-minute recovery sweep finish without waiting for 03:17 cron.
    monkeypatch.setattr(
        settings,
        "withdrawal_marker_hmac_secret",
        "test-only-withdrawal-marker-hmac-secret-32b",
    )

    async def boom_pool(_settings: Any) -> Any:
        raise ConnectionError("redis down")

    monkeypatch.setattr(queue_module, "create_pool", boom_pool)
    with caplog.at_level("ERROR", logger="app.worker"):
        res = asyncio.run(
            worker_module.run_pending_purge_recovery_sweep(
                {}, batch_size=1, now=now
            )
        )
    # Oldest (overdue) obligation is picked first.
    assert res["completed_inline"] == 1
    assert res["overdue"] == 1
    assert "exceeded 24h deadline" in caplog.text
    session.expire_all()
    assert session.get(Consent, c2.id).purged_at is not None  # type: ignore[union-attr]
    assert session.get(Consent, c1.id).purged_at is None  # type: ignore[union-attr]

    # Next tick completes the remaining approaching-deadline obligation.
    res2 = asyncio.run(
        worker_module.run_pending_purge_recovery_sweep({}, batch_size=1, now=now)
    )
    assert res2["completed_inline"] == 1
    session.expire_all()
    assert session.get(Consent, c1.id).purged_at is not None  # type: ignore[union-attr]
    assert session.get(Member, m1.id).login.startswith("withdrawn-")  # type: ignore[union-attr]
    assert t1.id is not None


def test_recovery_sweep_preserves_regrant_and_handles_multiple_generations(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, member, c1 = _seed_withdrawn_member(
        session, slug="r2-gen", github_id=806, login="alice"
    )
    # New active grant supersedes c1.
    grant_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    session.commit()
    monkeypatch.setattr(worker_module, "engine", engine)

    async def boom_pool(_settings: Any) -> Any:
        raise ConnectionError("redis down")

    monkeypatch.setattr(queue_module, "create_pool", boom_pool)
    skipped = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert skipped["skipped_regranted"] == 1
    assert skipped["completed_inline"] == 0
    session.expire_all()
    m_regrant = session.get(Member, member.id)
    assert m_regrant is not None and m_regrant.login == "alice" and m_regrant.active is True
    assert session.get(Consent, c1.id).purged_at is None  # type: ignore[union-attr]
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id,
                AuditLog.action == "member.personal_data_purged",
            )
        ).all()
        == []
    )

    # Later withdrawal creates a second distinct consent generation (c2).
    c2, changed = withdraw_consent(session, tenant.id, member.id, SCOPE_INGESTION)
    assert changed is True and c2 is not None and c2.id != c1.id
    session.commit()
    done = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert done["scanned"] == 2
    assert done["completed_inline"] + done["already_purged"] == 2
    assert done["completed_inline"] == 1
    assert done["already_purged"] == 1
    session.expire_all()
    assert session.get(Consent, c1.id).purged_at is not None  # type: ignore[union-attr]
    assert session.get(Consent, c2.id).purged_at is not None  # type: ignore[union-attr]
    assert (
        len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
        )
        == 1
    )


def test_recovery_sweep_ignores_legacy_and_isolates_per_obligation_errors(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    t_leg, m_leg, c_leg = _seed_withdrawn_member(
        session, slug="r2-legacy", github_id=807, login="legacyuser"
    )
    c_leg_row = session.get(Consent, c_leg.id)
    assert c_leg_row is not None
    c_leg_row.legacy_unreconciled = True
    session.add(c_leg_row)
    _t_ok, m_ok, _c_ok = _seed_withdrawn_member(
        session, slug="r2-ok", github_id=808, login="okuser"
    )
    _t_err, m_err, c_err = _seed_withdrawn_member(
        session, slug="r2-err", github_id=809, login="erruser"
    )
    c_err_row = session.get(Consent, c_err.id)
    assert c_err_row is not None
    c_err_row.withdrawn_at = datetime.now(UTC) - timedelta(hours=2)
    session.add(c_err_row)
    session.commit()
    monkeypatch.setattr(worker_module, "engine", engine)

    orig_recover = worker_module.recover_pending_member_purge

    async def flaky_recover(s: Session, **kwargs: Any) -> str:
        if kwargs["member_id"] == m_err.id:
            raise RuntimeError("isolated failure")
        return await orig_recover(s, **kwargs)

    async def boom_pool(_settings: Any) -> Any:
        raise ConnectionError("redis down")

    monkeypatch.setattr(worker_module, "recover_pending_member_purge", flaky_recover)
    monkeypatch.setattr(queue_module, "create_pool", boom_pool)
    summary = asyncio.run(worker_module.run_pending_purge_recovery_sweep({}))
    assert summary["total_pending"] == 2  # legacy row excluded
    assert summary["scanned"] == 2
    assert summary["errors"] == 1
    assert summary["completed_inline"] == 1

    session.expire_all()
    assert session.get(Member, m_leg.id).login == "legacyuser"  # type: ignore[union-attr]
    assert session.get(Member, m_err.id).login == "erruser"  # type: ignore[union-attr]
    assert session.get(Member, m_ok.id).login.startswith("withdrawn-")  # type: ignore[union-attr]
    assert t_leg.id is not None
