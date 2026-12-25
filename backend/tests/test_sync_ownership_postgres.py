"""Disposable PostgreSQL diagnostics for the #309 sync ownership race.

Run only against a disposable database as documented in
docs/qa/POSTGRES_SYNC_OWNERSHIP_DIAGNOSTICS.md. The three known-defect tests
use strict xfail markers: observed defects are reported as expected failures,
and a fixed test becomes a strict XPASS until its marker is removed. Setup and
other assertion failures remain failures. This module is not in backend CI.
"""

from __future__ import annotations

import os
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any, Self

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, create_engine, select
from starlette.requests import Request
from sync_diagnostic_url import parse_diagnostic_database_url

from app import models  # noqa: F401
from app.api import tenants as tenant_api
from app.auth.session import SessionData, create_session_token
from app.core.config import settings
from app.ingestion import backfill as backfill_module
from app.models import Installation, Repository, Tenant

_URL = os.environ.get("SYNC_DIAGNOSTIC_DATABASE_URL", "")
if not _URL:
    pytest.skip(
        "requires a disposable PostgreSQL URL; see docs/qa/POSTGRES_SYNC_OWNERSHIP_DIAGNOSTICS.md",
        allow_module_level=True,
    )
try:
    _DATABASE_URL = parse_diagnostic_database_url(_URL)
except ValueError as exc:
    pytest.exit(str(exc), returncode=2)

engine: Engine = create_engine(_URL, pool_pre_ping=True)


class ExpectedSyncDefect(AssertionError):
    """Raised only for a verified defect signature, not setup/test failures."""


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
    def paginate(
        self, _path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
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


@pytest.mark.xfail(
    strict=True,
    raises=ExpectedSyncDefect,
    reason="known defect: independent requests can both enter the real backfill service",
)
def test_two_simultaneous_sync_acquisitions_have_one_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slug, repo_id = seed_repo()
    first_entered = threading.Event()
    release_first = threading.Event()
    second_repo_read_started = threading.Event()
    roles = threading.local()
    paginate_entries: list[str] = []
    entries_lock = threading.Lock()

    def observe_second_claim(
        _connection: Any,
        _cursor: Any,
        statement: str,
        _parameters: Any,
        _context: Any,
        _executemany: bool,
    ) -> None:
        normalized = statement.lstrip().upper()
        if (
            getattr(roles, "value", None) == "second"
            and normalized.startswith("SELECT")
            and "REPOSITORY" in normalized
        ):
            second_repo_read_started.set()

    event.listen(engine, "before_cursor_execute", observe_second_claim)

    class GatedClient(EmptyGitHubClient):
        def paginate(
            self, path: str, *, params: dict[str, Any] | None = None
        ) -> Iterator[list[dict[str, Any]]]:
            with entries_lock:
                paginate_entries.append(getattr(roles, "value", "unknown"))
            if getattr(roles, "value", None) == "first" and path.endswith("/issues"):
                first_entered.set()
                assert release_first.wait(timeout=20), "first synthetic run was not released"
            yield from super().paginate(path, params=params)

    monkeypatch.setattr(tenant_api, "build_github_client", lambda _id: GatedClient())

    def call_as(role: str) -> int:
        roles.value = role
        try:
            return call_sync(slug, repo_id)
        finally:
            del roles.value

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(call_as, "first")
            assert first_entered.wait(timeout=20), "first request did not enter real pagination"
            second = pool.submit(call_as, "second")
            try:
                assert second_repo_read_started.wait(timeout=20), (
                    "second request did not reach its repository read"
                )
            finally:
                release_first.set()
            first_status = first.result(timeout=30)
            second_status = second.result(timeout=30)
    finally:
        release_first.set()
        event.remove(engine, "before_cursor_execute", observe_second_claim)

    if sorted((first_status, second_status)) == [200, 200] and paginate_entries.count("second"):
        raise ExpectedSyncDefect(
            "both independent requests entered the real backfill service and returned HTTP 200"
        )
    assert sorted((first_status, second_status)) == [200, 409]
    assert paginate_entries.count("first") > 0
    assert paginate_entries.count("second") == 0


@pytest.mark.xfail(
    strict=True,
    raises=ExpectedSyncDefect,
    reason="known defect: an unfenced old run can outlive stale takeover and overwrite the new run",
)
def test_live_sync_crossing_stale_timeout_is_rejected_or_fenced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = datetime(2026, 12, 25, 0, 0, tzinfo=UTC)
    slug, repo_id = seed_repo()
    old_run_paused = threading.Event()
    release_old_run = threading.Event()
    roles = threading.local()
    monkeypatch.setattr(backfill_module, "utcnow", lambda: started)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Self:
            value = started + timedelta(seconds=settings.sync_stale_timeout_seconds + 1)
            if tz is not None:
                value = value.astimezone(tz)
            return cls(
                value.year,
                value.month,
                value.day,
                value.hour,
                value.minute,
                value.second,
                value.microsecond,
                tzinfo=value.tzinfo,
                fold=value.fold,
            )

    monkeypatch.setattr(tenant_api, "datetime", FrozenDateTime)

    class GatedClient(EmptyGitHubClient):
        def paginate(
            self, path: str, *, params: dict[str, Any] | None = None
        ) -> Iterator[list[dict[str, Any]]]:
            if getattr(roles, "value", None) == "old" and path.endswith("/issues"):
                # BackfillService commits the first page before asking for the
                # next. Another session can now observe the aged sync row.
                yield []
                old_run_paused.set()
                assert release_old_run.wait(timeout=20), "old live run was not released"
                return
            yield from super().paginate(path, params=params)

    monkeypatch.setattr(tenant_api, "build_github_client", lambda _id: GatedClient())

    def controlled_rules(_session: Session, _tenant_id: uuid.UUID) -> tuple[None, str | None]:
        if getattr(roles, "value", None) == "old":
            return None, "synthetic old-run recomputation failure"
        return None, None

    monkeypatch.setattr(backfill_module, "execute_rules", controlled_rules)

    def call_as(role: str) -> int:
        roles.value = role
        try:
            return call_sync(slug, repo_id)
        finally:
            del roles.value

    with ThreadPoolExecutor(max_workers=2) as pool:
        old_run = pool.submit(call_as, "old")
        try:
            assert old_run_paused.wait(timeout=20), "old run did not persist and reach the barrier"
            second_status = call_as("new")
            with Session(engine) as session:
                newer = session.get(Repository, repo_id)
                assert newer is not None
                newer_terminal_status = newer.sync_status
        finally:
            release_old_run.set()
        first_status = old_run.result(timeout=30)

    with Session(engine) as session:
        final = session.get(Repository, repo_id)
        assert final is not None
        final_status = final.sync_status
    if second_status == 200 and newer_terminal_status == "ready" and final_status == "error":
        raise ExpectedSyncDefect(
            "a live old run was taken over after its timestamp aged and later overwrote ready"
        )
    assert first_status == 200
    assert second_status in (200, 409)
    if second_status == 200:
        with Session(engine) as session:
            assert newer_terminal_status == "ready"
            assert final_status == "ready", "old run overwrote newer terminal state"


@pytest.mark.xfail(
    strict=True,
    raises=ExpectedSyncDefect,
    reason="known defect: ownership is cleared before recomputation and old terminal writes are unfenced",
)
def test_recompute_window_fences_old_run_terminal_write(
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
            during_old_run = session.get(Repository, repo_id)
            assert during_old_run is not None
            observed_sync_started_at = during_old_run.sync_started_at
        try:
            newer_status = call_sync(slug, repo_id)
            with Session(engine) as session:
                newer_state = session.get(Repository, repo_id)
                assert newer_state is not None
                newer_terminal_status = newer_state.sync_status
        finally:
            release_old_run.set()
        old_status = old_run.result(timeout=30)

    with Session(engine) as session:
        final = session.get(Repository, repo_id)
        assert final is not None
        final_status = final.sync_status

    if newer_status == 200 and newer_terminal_status == "ready" and final_status == "error":
        raise ExpectedSyncDefect(
            "old run overwrote the newer terminal state after recomputation; "
            f"observed sync_started_at={observed_sync_started_at!r}"
        )
    assert newer_status in (200, 409)
    assert old_status == 200
    if newer_status == 200:
        assert newer_terminal_status == "ready"
        assert final_status == "ready", (
            "old run overwrote the newer terminal state after recomputation; "
            f"observed sync_started_at={observed_sync_started_at!r}"
        )


def test_interrupted_run_without_live_owner_can_recover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slug, repo_id = seed_repo(sync_status="syncing", sync_started_at=None)
    install_empty_client(monkeypatch)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Self:
            value = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
            if tz is not None:
                value = value.astimezone(tz)
            return cls(
                value.year,
                value.month,
                value.day,
                value.hour,
                value.minute,
                value.second,
                value.microsecond,
                tzinfo=value.tzinfo,
                fold=value.fold,
            )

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
