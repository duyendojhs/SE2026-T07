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
) -> bytes:
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    data = serialize_result(
        function=function,
        args=args,
        kwargs={},
        job_try=1,
        enqueue_time_ms=now_ms - 2000,
        success=success,
        result=result,
        start_ms=now_ms - 1000,
        finished_ms=now_ms,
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
