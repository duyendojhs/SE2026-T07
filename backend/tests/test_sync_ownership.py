"""Exclusive sync ownership, heartbeat liveness, and fencing tests (#347)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api import tenants as tenant_api
from app.auth.session import SessionData, create_session_token
from app.core.config import settings
from app.ingestion import backfill as backfill_module
from app.ingestion.backfill import BackfillService
from app.ingestion.sync_lock import (
    SyncOwnershipLostError,
    complete_sync_ownership,
    renew_sync_heartbeat,
    try_acquire_sync_ownership,
)
from app.models import Installation, Issue, Repository, Tenant


def _seed(
    session: Session,
    slug: str,
    *,
    github_id: int = 100,
    sync_status: str = "ready",
    sync_started_at: datetime | None = None,
    sync_heartbeat_at: datetime | None = None,
    sync_owner_token: uuid.UUID | None = None,
) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id,
        installation_id=github_id + 1000,
        account_login="acme",
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=github_id,
        full_name=f"acme/repo-{github_id}",
        sync_status=sync_status,
        sync_started_at=sync_started_at,
        sync_heartbeat_at=sync_heartbeat_at,
        sync_owner_token=sync_owner_token,
    )
    session.add(repo)
    session.commit()
    session.refresh(repo)
    return tenant, repo


def _login(client: TestClient, slug: str, github_id: int = 9001) -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login="owner1", tenant_slug=slug, role="owner")
    )
    client.cookies.set("gpc_session", token)


def test_atomic_acquire_grants_single_owner_and_rejects_second(session: Session) -> None:
    now = datetime(2026, 12, 26, 4, 0, tzinfo=UTC)
    tenant, repo = _seed(session, "sync-exclusive")

    first = try_acquire_sync_ownership(
        session,
        tenant_id=tenant.id,
        repo_id=repo.id,
        stale_timeout_seconds=1200,
        now=now,
    )
    assert first is not None

    second = try_acquire_sync_ownership(
        session,
        tenant_id=tenant.id,
        repo_id=repo.id,
        stale_timeout_seconds=1200,
        now=now + timedelta(seconds=10),
    )
    assert second is None

    session.refresh(repo)
    assert repo.sync_status == "syncing"
    assert repo.sync_owner_token == first


def test_live_run_with_old_started_at_but_fresh_heartbeat_cannot_be_stolen(
    session: Session,
) -> None:
    now = datetime(2026, 12, 26, 4, 0, tzinfo=UTC)
    old_start = now - timedelta(seconds=2400)
    fresh_heartbeat = now - timedelta(seconds=30)
    owner = uuid.uuid4()
    tenant, repo = _seed(
        session,
        "sync-live-heartbeat",
        sync_status="syncing",
        sync_started_at=old_start,
        sync_heartbeat_at=fresh_heartbeat,
        sync_owner_token=owner,
    )

    stolen = try_acquire_sync_ownership(
        session,
        tenant_id=tenant.id,
        repo_id=repo.id,
        stale_timeout_seconds=1200,
        now=now,
    )
    assert stolen is None
    session.refresh(repo)
    assert repo.sync_owner_token == owner


def test_fenced_old_owner_cannot_write_chunks_or_overwrite_terminal_state(
    session: Session,
) -> None:
    now = datetime(2026, 12, 26, 4, 0, tzinfo=UTC)
    tenant, repo = _seed(session, "sync-fenced-write")
    old_token = try_acquire_sync_ownership(
        session,
        tenant_id=tenant.id,
        repo_id=repo.id,
        stale_timeout_seconds=1200,
        now=now,
    )
    assert old_token is not None

    # After genuine heartbeat expiry, a new owner atomically takes over and finishes ready.
    new_token = try_acquire_sync_ownership(
        session,
        tenant_id=tenant.id,
        repo_id=repo.id,
        stale_timeout_seconds=1200,
        now=now + timedelta(seconds=1500),
    )
    assert new_token is not None and new_token != old_token
    complete_sync_ownership(
        session,
        tenant_id=tenant.id,
        repo_id=repo.id,
        owner_token=new_token,
        status="ready",
        sync_error=None,
        last_synced_at=now + timedelta(seconds=1510),
    )

    # Stale old owner tries to persist a new issue + heartbeat, and then terminal error.
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=777001,
            number=777,
            title="Stale owner write",
            state="open",
            created_at=now,
            updated_at=now,
        )
    )
    with pytest.raises(SyncOwnershipLostError):
        renew_sync_heartbeat(
            session,
            tenant_id=tenant.id,
            repo_id=repo.id,
            owner_token=old_token,
            now=now + timedelta(seconds=1520),
        )
    # Chunk write must have been rolled back.
    assert session.exec(select(Issue).where(Issue.github_id == 777001)).first() is None

    with pytest.raises(SyncOwnershipLostError):
        complete_sync_ownership(
            session,
            tenant_id=tenant.id,
            repo_id=repo.id,
            owner_token=old_token,
            status="error",
            sync_error="old run failure",
        )
    session.refresh(repo)
    assert repo.sync_status == "ready"
    assert repo.sync_error is None
    assert repo.sync_owner_token is None


def test_ownership_remains_active_during_execute_rules_and_cross_tenant_is_404(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "sync_cooldown_seconds", 0)
    _tenant_a, repo_a = _seed(session, "sync-rules-a", github_id=201)
    _tenant_b, _repo_b = _seed(session, "sync-rules-b", github_id=202)
    observed: dict[str, Any] = {}

    class EmptyClient:
        def paginate(
            self, _path: str, *, params: dict[str, Any] | None = None
        ) -> Iterator[list[dict[str, Any]]]:
            del params
            yield []

        def close(self) -> None:
            pass

    monkeypatch.setattr(tenant_api, "build_github_client", lambda _id: EmptyClient())

    def spy_rules(sess: Session, tid: uuid.UUID) -> tuple[None, None]:
        del tid
        current = sess.get(Repository, repo_a.id)
        assert current is not None
        observed["sync_status"] = current.sync_status
        observed["sync_started_at"] = current.sync_started_at
        observed["sync_heartbeat_at"] = current.sync_heartbeat_at
        observed["sync_owner_token"] = current.sync_owner_token
        return None, None

    monkeypatch.setattr(backfill_module, "execute_rules", spy_rules)

    # Cross-tenant denial returns 404 and leaves repo_a untouched.
    _login(client, "sync-rules-b", 9002)
    denied = client.post(f"/api/v1/tenants/sync-rules-b/repos/{repo_a.id}/sync")
    assert denied.status_code == 404
    session.refresh(repo_a)
    assert repo_a.sync_status == "ready"

    # Authorized sync keeps ownership active through execute_rules, then clears cleanly.
    _login(client, "sync-rules-a", 9001)
    ok = client.post(f"/api/v1/tenants/sync-rules-a/repos/{repo_a.id}/sync")
    assert ok.status_code == 200
    assert observed["sync_status"] == "syncing"
    assert observed["sync_started_at"] is not None
    assert observed["sync_heartbeat_at"] is not None
    assert observed["sync_owner_token"] is not None

    session.refresh(repo_a)
    assert repo_a.sync_status == "ready"
    assert repo_a.sync_started_at is None
    assert repo_a.sync_heartbeat_at is None
    assert repo_a.sync_owner_token is None


def test_backfill_service_aborts_cleanly_when_fenced_mid_run(session: Session) -> None:
    now = datetime(2026, 12, 26, 4, 0, tzinfo=UTC)
    tenant, repo = _seed(session, "sync-midrun-fence", github_id=301)
    old_token = try_acquire_sync_ownership(
        session,
        tenant_id=tenant.id,
        repo_id=repo.id,
        stale_timeout_seconds=1200,
        now=now,
    )
    assert old_token is not None

    class FencedClient:
        def paginate(
            self, path: str, *, params: dict[str, Any] | None = None
        ) -> Iterator[list[dict[str, Any]]]:
            del params
            if path.endswith("/issues"):
                # Simulate another owner superseding the token while old run fetches issues.
                new_token = try_acquire_sync_ownership(
                    session,
                    tenant_id=tenant.id,
                    repo_id=repo.id,
                    stale_timeout_seconds=0,
                    now=now + timedelta(seconds=10),
                )
                assert new_token is not None
                complete_sync_ownership(
                    session,
                    tenant_id=tenant.id,
                    repo_id=repo.id,
                    owner_token=new_token,
                    status="ready",
                    sync_error=None,
                )
                yield [
                    {
                        "id": 9991,
                        "number": 99,
                        "title": "Should roll back",
                        "state": "open",
                        "created_at": "2026-12-20T00:00:00Z",
                        "updated_at": "2026-12-20T00:00:00Z",
                    }
                ]
                return
            yield []

    with pytest.raises(SyncOwnershipLostError):
        BackfillService(
            session,
            FencedClient(),
            tenant_id=tenant.id,
            repo=repo,
            owner_token=old_token,
        ).run()

    assert session.exec(select(Issue).where(Issue.github_id == 9991)).first() is None
    session.refresh(repo)
    assert repo.sync_status == "ready"
