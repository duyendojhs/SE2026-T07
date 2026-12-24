"""Sync guard: 409 while syncing, 429 + Retry-After inside the cooldown (#244)."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.auth.session import SessionData, create_session_token
from app.core.config import settings
from app.models import Repository, Tenant

SLUG = "sync-guard"


def _repo(session: Session, **fields: object) -> Repository:
    tenant = Tenant(slug=SLUG, name=SLUG)
    session.add(tenant)
    session.commit()
    repo = Repository(tenant_id=tenant.id, github_id=1, full_name="acme/guard", **fields)
    session.add(repo)
    session.commit()
    return repo


def _login(client: TestClient) -> None:
    token = create_session_token(
        SessionData(github_id=1, login="owner", tenant_slug=SLUG, role="owner")
    )
    client.cookies.set("gpc_session", token)


def _sync(client: TestClient, repo: Repository):
    return client.post(f"/api/v1/tenants/{SLUG}/repos/{repo.id}/sync")


def test_sync_rejects_persisted_syncing_state_with_409(
    client: TestClient, session: Session
) -> None:
    # A stale last-sync timestamp cannot prove the in-flight sync is stale:
    # this schema does not persist when the current run started.
    repo = _repo(
        session,
        sync_status="syncing",
        last_synced_at=datetime.now(UTC) - timedelta(days=30),
    )
    _login(client)
    response = _sync(client, repo)
    assert response.status_code == 409
    assert response.json() == {"detail": "sync already in progress"}


@pytest.mark.parametrize("aware", [True, False])
def test_sync_inside_cooldown_returns_429_with_retry_after(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch, aware: bool
) -> None:
    monkeypatch.setattr(settings, "sync_cooldown_seconds", 300)
    last = datetime.now(UTC) - timedelta(seconds=100)
    repo = _repo(session, last_synced_at=last if aware else last.replace(tzinfo=None))
    _login(client)

    response = _sync(client, repo)

    assert response.status_code == 429
    assert 195 <= int(response.headers["Retry-After"]) <= 200


def test_sync_after_cooldown_expiry_passes_guard(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "sync_cooldown_seconds", 300)
    repo = _repo(session, last_synced_at=datetime.now(UTC) - timedelta(seconds=301))
    _login(client)
    # Guard passed: the repo has no installation, so the next check answers 400.
    assert _sync(client, repo).status_code == 400


def test_sync_cooldown_disabled_with_zero(client: TestClient, session: Session) -> None:
    repo = _repo(session, last_synced_at=datetime.now(UTC))
    _login(client)
    assert _sync(client, repo).status_code == 400
