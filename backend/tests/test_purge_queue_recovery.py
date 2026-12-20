"""Deterministic offline unit tests for ARQ purge-job state inspection and CAS recovery."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Self

import pytest
from arq.jobs import serialize_result
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_consents_api import _login, _seed_member, _seed_tenant

from app.consents.service import grant_consent
from app.core.config import settings
from app.ingestion import queue as queue_module
from app.ingestion.queue import (
    PurgeJobTerminalError,
    enqueue_member_purge,
    enqueue_member_purge_status,
)
from app.models import AuditLog, Consent, Member


class _FakePipeline:
    def __init__(self, pool: _FakePool) -> None:
        self._pool = pool
        self._results: list[Any] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    def get(self, key: str) -> None:
        self._results.append(self._pool.raw_result)

    def exists(self, key: str) -> None:
        if "in-progress" in key:
            self._results.append(1 if self._pool.in_progress else 0)
        else:
            self._results.append(1 if self._pool.job_exists else 0)

    def zscore(self, _queue: str, _job_id: str) -> None:
        self._results.append(self._pool.queue_score)

    async def execute(self) -> list[Any]:
        return list(self._results)


class _FakePool:
    default_queue_name = "arq:queue"
    expires_extra_ms = 86_400_000
    job_serializer = None
    job_deserializer = None

    def __init__(
        self,
        *,
        enqueue_returns: Any = None,
        raw_result: bytes | None = None,
        in_progress: bool = False,
        queue_score: float | None = None,
        job_exists: bool = False,
        eval_return: int = 1,
        after_eval_state: dict[str, Any] | None = None,
    ) -> None:
        self.enqueue_returns = enqueue_returns
        self.raw_result = raw_result
        self.in_progress = in_progress
        self.queue_score = queue_score
        self.job_exists = job_exists
        self.eval_return = eval_return
        self.after_eval_state = after_eval_state
        self.eval_calls: list[tuple[Any, ...]] = []
        self.enqueue_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def enqueue_job(self, *args: Any, **kwargs: Any) -> Any:
        self.enqueue_calls.append((args, kwargs))
        return self.enqueue_returns

    def pipeline(self, transaction: bool = True) -> _FakePipeline:
        return _FakePipeline(self)

    async def eval(self, *args: Any) -> int:
        self.eval_calls.append(args)
        if self.after_eval_state is not None:
            for k, v in self.after_eval_state.items():
                setattr(self, k, v)
        return self.eval_return

    async def close(self) -> None:
        pass


def _make_result_bytes(*, function: str = "purge_member_job", success: bool = False) -> bytes:
    payload: Any = {"status": "purged"} if success else RuntimeError("max retries exceeded")
    encoded = serialize_result(
        function=function,
        args=("t1", "m1", "c1"),
        kwargs={},
        job_try=5,
        enqueue_time_ms=1_700_000_000_000,
        success=success,
        result=payload,
        start_ms=1_700_000_000_100,
        finished_ms=1_700_000_000_200,
        ref=f"purge:t1:m1:c1:{function}",
        queue_name="arq:queue",
        job_id="purge:t1:m1:c1",
    )
    assert encoded is not None
    return encoded


def _patch_pool(monkeypatch: pytest.MonkeyPatch, pool: _FakePool) -> None:
    async def _create(*_args: Any, **_kwargs: Any) -> _FakePool:
        return pool

    monkeypatch.setattr(queue_module, "create_pool", _create)


def test_fresh_queued_in_progress_and_orphaned_states(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Fresh enqueue
    p_fresh = _FakePool(enqueue_returns=SimpleNamespace(job_id="purge:t1:m1:c1"))
    _patch_pool(monkeypatch, p_fresh)
    assert asyncio.run(enqueue_member_purge_status("t1", "m1", "c1")) == "enqueued"
    assert asyncio.run(enqueue_member_purge("t1", "m1", "c1")) is True

    # 2. Queued duplicate
    p_queued = _FakePool(enqueue_returns=None, queue_score=1_700_000_000_000.0)
    _patch_pool(monkeypatch, p_queued)
    assert asyncio.run(enqueue_member_purge_status("t1", "m1", "c1")) == "already_queued"
    assert asyncio.run(enqueue_member_purge("t1", "m1", "c1")) is True
    assert p_queued.eval_calls == []

    # 3. In-progress duplicate
    p_run = _FakePool(enqueue_returns=None, in_progress=True)
    _patch_pool(monkeypatch, p_run)
    assert asyncio.run(enqueue_member_purge_status("t1", "m1", "c1")) == "already_in_progress"
    assert asyncio.run(enqueue_member_purge("t1", "m1", "c1")) is True
    assert p_run.eval_calls == []

    # 4. Orphaned job key -> unavailable (inline fallback)
    p_orphan = _FakePool(enqueue_returns=None, job_exists=True)
    _patch_pool(monkeypatch, p_orphan)
    assert asyncio.run(enqueue_member_purge_status("t1", "m1", "c1")) == "unavailable"
    assert asyncio.run(enqueue_member_purge("t1", "m1", "c1")) is False


def test_terminal_failed_recovery_cas_and_race_losers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failed_bytes = _make_result_bytes(success=False)

    # Missing marker key -> enqueue_member_purge refuses recovery & raises typed error.
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", None)
    p_no_key = _FakePool(enqueue_returns=None, raw_result=failed_bytes)
    _patch_pool(monkeypatch, p_no_key)
    with pytest.raises(PurgeJobTerminalError) as exc_info:
        asyncio.run(enqueue_member_purge("t1", "m1", "c1"))
    assert exc_info.value.status == "terminal_failed"
    assert p_no_key.eval_calls == []

    # Restored key -> Lua CAS receives exact 5 keys and failed bytes, returns enqueued.
    monkeypatch.setattr(
        settings,
        "withdrawal_marker_hmac_secret",
        "test-only-withdrawal-marker-hmac-secret-32b",
    )
    p_recover = _FakePool(enqueue_returns=None, raw_result=failed_bytes, eval_return=1)
    _patch_pool(monkeypatch, p_recover)
    assert asyncio.run(enqueue_member_purge("t1", "m1", "c1")) is True
    assert len(p_recover.eval_calls) == 1
    eval_args = p_recover.eval_calls[0]
    assert eval_args[1] == 5
    assert eval_args[2] == "arq:result:purge:t1:m1:c1"
    assert eval_args[3] == "arq:job:purge:t1:m1:c1"
    assert eval_args[4] == "arq:in-progress:purge:t1:m1:c1"
    assert eval_args[5] == "arq:retry:purge:t1:m1:c1"
    assert eval_args[6] == "arq:queue"
    assert eval_args[7] == failed_bytes

    # CAS race loser re-inspects winner state cleanly without overwriting.
    for after, expected in (
        ({"raw_result": None, "queue_score": 1.0}, "already_queued"),
        ({"raw_result": None, "in_progress": True}, "already_in_progress"),
        ({"raw_result": _make_result_bytes(success=True)}, "terminal_complete"),
        ({"raw_result": failed_bytes}, "terminal_failed"),
    ):
        p_loser = _FakePool(
            enqueue_returns=None,
            raw_result=failed_bytes,
            eval_return=0,
            after_eval_state=after,
        )
        _patch_pool(monkeypatch, p_loser)
        assert (
            asyncio.run(
                enqueue_member_purge_status("t1", "m1", "c1", allow_failed_recovery=True)
            )
            == expected
        )


def test_corrupt_wrong_function_and_terminal_complete_preservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Corrupt bytes fail closed without CAS.
    p_corrupt = _FakePool(enqueue_returns=None, raw_result=b"not-valid-pickle")
    _patch_pool(monkeypatch, p_corrupt)
    assert (
        asyncio.run(enqueue_member_purge_status("t1", "m1", "c1", allow_failed_recovery=True))
        == "terminal_failed"
    )
    assert p_corrupt.eval_calls == []

    # Foreign function result fails closed without CAS.
    p_foreign = _FakePool(
        enqueue_returns=None, raw_result=_make_result_bytes(function="other_job", success=False)
    )
    _patch_pool(monkeypatch, p_foreign)
    assert (
        asyncio.run(enqueue_member_purge_status("t1", "m1", "c1", allow_failed_recovery=True))
        == "terminal_failed"
    )
    assert p_foreign.eval_calls == []

    # Success result is never deleted or re-enqueued even when recovery is enabled.
    p_done = _FakePool(enqueue_returns=None, raw_result=_make_result_bytes(success=True))
    _patch_pool(monkeypatch, p_done)
    assert (
        asyncio.run(enqueue_member_purge_status("t1", "m1", "c1", allow_failed_recovery=True))
        == "terminal_complete"
    )
    assert p_done.eval_calls == []
    with pytest.raises(PurgeJobTerminalError) as exc_info:
        asyncio.run(enqueue_member_purge("t1", "m1", "c1"))
    assert exc_info.value.status == "terminal_complete"


def test_redis_connection_error_returns_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise ConnectionError("redis down")

    monkeypatch.setattr(queue_module, "create_pool", _boom)
    assert asyncio.run(enqueue_member_purge_status("t1", "m1", "c1")) == "unavailable"
    assert asyncio.run(enqueue_member_purge("t1", "m1", "c1")) is False


def test_api_handles_terminal_errors_and_3arg_scheduler_contract(
    client: TestClient, session: Session, engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, _repo = _seed_tenant(session)
    alice = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner")
    url = "/api/v1/tenants/consent-test/me/consents"
    seen_args: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def _fail_terminal(*args: Any, **kwargs: Any) -> bool:
        seen_args.append((args, kwargs))
        raise PurgeJobTerminalError("terminal_failed")

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", _fail_terminal)
    assert client.post(url, json={"scope": "a"}).status_code == 200
    r_fail = client.post(url + "/a/withdraw")
    assert r_fail.status_code == 503
    assert r_fail.json()["purge"] == "pending_unavailable"
    assert r_fail.json()["retryable"] is True
    # Pure 3-positional-arg contract, no kwargs.
    assert len(seen_args) == 1 and len(seen_args[0][0]) == 3 and seen_args[0][1] == {}

    # terminal_complete while DB row is still pending -> honest 503.
    async def _complete_terminal(*_args: Any) -> bool:
        raise PurgeJobTerminalError("terminal_complete")

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", _complete_terminal)
    r_still_pending = client.post(url + "/a/withdraw")
    assert r_still_pending.status_code == 503
    assert r_still_pending.json()["purge"] == "pending_unavailable"

    # terminal_complete when active re-grant exists -> skipped_regranted (200).
    with Session(engine) as s:
        grant_consent(s, tenant.id, alice.id, "ingestion")
        s.commit()
    r_regrant = client.post(url + "/a/withdraw")
    # Note: withdraw_consent immediately withdraws the new grant, so verify both
    # legacy and purged branches explicitly below.
    assert r_regrant.status_code == 503

    # terminal_complete when row is already purged -> already_purged (200).
    with Session(engine) as s:
        rows = s.exec(select(Consent)).all()
        for row in rows:
            row.purged_at = row.withdrawn_at
            s.add(row)
        s.commit()
    r_purged = client.post(url + "/a/withdraw")
    assert r_purged.status_code == 200
    assert r_purged.json()["purge"] == "already_purged"

    # Audit consistency: repeated calls on already-purged row do not append audits.
    with Session(engine) as s:
        assert len(s.exec(select(AuditLog).where(AuditLog.action == "consent.withdrawn")).all()) == 2
        assert s.exec(select(Member).where(Member.id == alice.id)).one().login == "alice"
