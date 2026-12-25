"""Disposable PostgreSQL diagnostics for the #309 sync ownership race.

Run only through RUN_POSTGRES_SYNC_QA.ps1. Expected current defects are
reported as strict xfails; this file is not part of the backend CI suite.
"""

from __future__ import annotations

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy.engine import Engine
from sqlmodel import Session, create_engine, select
from starlette.requests import Request

from app import models  # noqa: F401
from app.api import tenants as tenant_api
from app.auth.session import SessionData, create_session_token
from app.core.config import settings
from app.ingestion import backfill as backfill_module
from app.models import Installation, Repository, Tenant

_URL = os.environ.get("SYNC_DIAGNOSTIC_DATABASE_URL", "")
if not _URL.startswith("postgresql+psycopg://") or "@127.0.0.1:" not in _URL:
    pytest.skip("requires the script-provisioned loopback PostgreSQL URL", allow_module_level=True)
if "/se_sync_qa_" not in _URL:
    pytest.exit("refusing a database outside the se_sync_qa_* disposable namespace", returncode=2)

engine: Engine = create_engine(_URL, pool_pre_ping=True)


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "sync_cooldown_seconds", 0)
    monkeypatch.setattr(settings, "sync_stale_timeout_seconds", 1_200)
    monkeypatch.setattr(settings, "audit_checkpoint_path", None)
    monkeypatch.setattr(
        settings, "withdrawal_marker_hmac_secret", "qa-only-marker-key-32-bytes-long"
    )


@pytest.fixture(scope="session", autouse=True)
def dispose_engine() -> Any:
    yield
    engine.dispose()


class EmptyGitHubClient:
    def paginate(self, _path: str, *, params: dict[str, Any] | None = None):
        del params
        yield []

    def close(self) -> None:
        pass


def seed_repo(
    *,
    slug: str | None = None,
    sync_status: str = "ready",
    sync_started_at: datetime | None = None,
    last_synced_at: datetime | None = None,
) -> tuple[str, uuid.UUID]:
    tenant_slug = slug or f"qa-sync-{uuid.uuid4().hex[:12]}"
    with Session(engine) as session:
        tenant = Tenant(slug=tenant_slug, name="Disposable sync QA")
        session.add(tenant)
        session.flush()
        installation = Installation(
            tenant_id=tenant.id,
            installation_id=int(uuid.uuid4().int % 2_000_000_000) + 1,
            account_login="qa-synthetic-owner",
        )
        session.add(installation)
        session.flush()
        repo = Repository(
            tenant_id=tenant.id,
            installation_id=installation.id,
            github_id=int(uuid.uuid4().int % 2_000_000_000) + 1,
            full_name=f"qa-synthetic/{uuid.uuid4().hex[:12]}",
            sync_status=sync_status,
            sync_started_at=sync_started_at,
            last_synced_at=last_synced_at,
        )
        session.add(repo)
        session.commit()
        return tenant_slug, repo.id


def request_for(slug: str) -> Request:
    token = create_session_token(
        SessionData(
            github_id=9_999_999,
            login="qa-synthetic-owner",
            tenant_slug=slug,
            role="owner",
        )
    )
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": f"/api/v1/tenants/{slug}/repos/sync",
            "raw_path": f"/api/v1/tenants/{slug}/repos/sync".encode(),
            "query_string": b"",
            "headers": [(b"cookie", f"gpc_session={token}".encode())],
            "server": ("127.0.0.1", 8000),
            "client": ("127.0.0.1", 50_000),
        }
    )


def call_sync(slug: str, repo_id: uuid.UUID) -> int:
    with Session(engine) as session:
        try:
            tenant_api.sync_repo(session, request_for(slug), slug, repo_id)
        except HTTPException as exc:
            return exc.status_code
        return 200


def install_empty_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        tenant_api, "build_github_client", lambda _installation_id: EmptyGitHubClient()
    )


def test_expected_defect_two_simultaneous_sync_acquisitions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slug, repo_id = seed_repo()
    install_empty_client(monkeypatch)
    gate = threading.Barrier(2)
    lock = threading.Lock()
    entries = 0

    class GatedService:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def run(self) -> SimpleNamespace:
            nonlocal entries
            with lock:
                entries += 1
            gate.wait(timeout=20)
            return SimpleNamespace(
                status="ready", counts={}, errors=[], issue_title_undo_handles=[]
            )

    monkeypatch.setattr(tenant_api, "BackfillService", GatedService)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: call_sync(slug, repo_id), range(2)))

    if entries == 2:
        pytest.xfail(
            f"expected defect reproduced: both independent requests entered backfill; statuses={results}"
        )
    assert entries == 1, f"expected at most one sync owner, observed {entries}"
    assert sorted(results) == [200, 409]


def test_expected_defect_live_sync_can_be_stolen_after_stale_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = datetime(2026, 12, 25, 0, 0, tzinfo=UTC)
    slug, repo_id = seed_repo()
    install_empty_client(monkeypatch)
    entered = threading.Event()
    release = threading.Event()
    calls = 0
    lock = threading.Lock()

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            value = started + timedelta(seconds=settings.sync_stale_timeout_seconds + 1)
            return value if tz is None else value.astimezone(tz)

    monkeypatch.setattr(tenant_api, "datetime", FrozenDateTime)

    class ControlledService:
        def __init__(
            self, session: Session, _client: Any, *, repo: Repository, **_kwargs: Any
        ) -> None:
            self.session = session
            self.repo = repo

        def run(self) -> SimpleNamespace:
            nonlocal calls
            with lock:
                calls += 1
                call_number = calls
            self.repo.sync_status = "syncing"
            self.repo.sync_started_at = started
            self.session.add(self.repo)
            self.session.commit()
            if call_number == 1:
                entered.set()
                assert release.wait(timeout=20)
            self.repo.sync_status = "ready"
            self.repo.sync_started_at = None
            self.session.add(self.repo)
            self.session.commit()
            return SimpleNamespace(
                status="ready", counts={}, errors=[], issue_title_undo_handles=[]
            )

    monkeypatch.setattr(tenant_api, "BackfillService", ControlledService)
    with ThreadPoolExecutor(max_workers=2) as pool:
        old_run = pool.submit(call_sync, slug, repo_id)
        assert entered.wait(timeout=20), "first run did not acquire the synthetic gate"
        second_status = call_sync(slug, repo_id)
        release.set()
        first_status = old_run.result(timeout=20)

    if second_status == 200 and calls == 2:
        pytest.xfail(
            "expected defect reproduced: second request recovered a still-live run past the timeout"
        )
    assert second_status == 409
    assert first_status == 200


def test_expected_defect_recovery_during_rule_recompute_and_old_run_overwrite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slug, repo_id = seed_repo()
    install_empty_client(monkeypatch)
    entered_rule_recompute = threading.Event()
    release_old_run = threading.Event()
    calls = 0
    lock = threading.Lock()

    def controlled_rules(_session: Session, _tenant_id: uuid.UUID) -> tuple[None, str | None]:
        nonlocal calls
        with lock:
            calls += 1
            call_number = calls
        if call_number == 1:
            entered_rule_recompute.set()
            assert release_old_run.wait(timeout=20)
            return None, "synthetic old-run recomputation failure"
        return None, None

    monkeypatch.setattr(backfill_module, "execute_rules", controlled_rules)
    with ThreadPoolExecutor(max_workers=2) as pool:
        old_run = pool.submit(call_sync, slug, repo_id)
        assert entered_rule_recompute.wait(timeout=20), "old run did not reach rule recomputation"
        with Session(engine) as session:
            repo = session.get(Repository, repo_id)
            assert repo is not None
            assert repo.sync_status == "syncing"
            assert repo.sync_started_at is None
        newer_status = call_sync(slug, repo_id)
        with Session(engine) as session:
            newer_state = session.get(Repository, repo_id)
            assert newer_state is not None
            newer_terminal_status = newer_state.sync_status
        release_old_run.set()
        old_status = old_run.result(timeout=30)

    with Session(engine) as session:
        final = session.get(Repository, repo_id)
        assert final is not None
        final_status = final.sync_status

    if newer_status == 200 and newer_terminal_status == "ready" and final_status == "error":
        pytest.xfail(
            "expected defect reproduced: sync_started_at cleared during active rule recomputation; "
            "newer run reached ready, then old run overwrote terminal status to error"
        )
    assert newer_status == 409
    assert old_status == 200


def test_expected_defect_old_run_can_write_after_newer_run_acquires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Companion record of the barrier ordering from the previous scenario."""
    slug, repo_id = seed_repo()
    install_empty_client(monkeypatch)
    old_entered = threading.Event()
    let_old_finish = threading.Event()
    calls = 0
    lock = threading.Lock()

    def controlled_rules(_session: Session, _tenant_id: uuid.UUID) -> tuple[None, str | None]:
        nonlocal calls
        with lock:
            calls += 1
            number = calls
        if number == 1:
            old_entered.set()
            assert let_old_finish.wait(timeout=20)
            return None, "synthetic fenced-write probe"
        return None, None

    monkeypatch.setattr(backfill_module, "execute_rules", controlled_rules)
    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(call_sync, slug, repo_id)
        assert old_entered.wait(timeout=20)
        newer = call_sync(slug, repo_id)
        with Session(engine) as session:
            state_after_newer = session.get(Repository, repo_id)
            assert state_after_newer is not None
            assert state_after_newer.sync_status == "ready"
        let_old_finish.set()
        old_result = old.result(timeout=30)

    with Session(engine) as session:
        final = session.get(Repository, repo_id)
        assert final is not None
        if newer == 200 and final.sync_status == "error":
            pytest.xfail(
                "expected defect reproduced: unfenced old run committed terminal error after newer ready run"
            )
        assert final.sync_status == "ready"
    assert old_result == 200


def test_interrupted_run_without_live_owner_can_recover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slug, repo_id = seed_repo(sync_status="syncing", sync_started_at=None)
    install_empty_client(monkeypatch)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            value = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
            return value if tz is None else value.astimezone(tz)

    monkeypatch.setattr(tenant_api, "datetime", FrozenDateTime)
    status = call_sync(slug, repo_id)
    with Session(engine) as session:
        repo = session.get(Repository, repo_id)
        assert repo is not None
        assert repo.sync_status == "ready"
        assert repo.sync_started_at is None
    assert status == 200


def test_sync_route_cannot_cross_tenant_repository_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slug_a, repo_a = seed_repo()
    slug_b, repo_b = seed_repo()
    install_empty_client(monkeypatch)
    status = call_sync(slug_a, repo_b)
    with Session(engine) as session:
        repo = session.get(Repository, repo_a)
        assert repo is not None
        assert repo.sync_status == "ready"
        assert (
            session.exec(select(Repository).where(Repository.id == repo_b)).one().sync_status
            == "ready"
        )
    assert slug_a != slug_b
    assert status == 404
