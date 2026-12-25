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


def test_sync_rejects_fresh_syncing_run_even_when_last_sync_is_old(
    client: TestClient, session: Session
) -> None:
    # Freshness belongs to this run's start time. An old completed-sync
    # timestamp cannot make a currently active run stale.
    repo = _repo(
        session,
        sync_status="syncing",
        sync_started_at=datetime.now(UTC),
        last_synced_at=datetime.now(UTC) - timedelta(days=30),
    )
    _login(client)
    response = _sync(client, repo)
    assert response.status_code == 409
    assert response.json() == {"detail": "sync already in progress"}


@pytest.mark.parametrize("aware", [True, False])
def test_sync_recovers_stale_syncing_repo(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch, aware: bool
) -> None:
    monkeypatch.setattr(settings, "sync_stale_timeout_seconds", 1200)
    stale = datetime.now(UTC) - timedelta(seconds=1201)
    repo = _repo(
        session,
        sync_status="syncing",
        sync_started_at=stale if aware else stale.replace(tzinfo=None),
    )
    _login(client)
    # Guard recovered: the repo has no installation, so the next check answers 400.
    assert _sync(client, repo).status_code == 400
    session.refresh(repo)
    assert repo.sync_status == "error"
    assert repo.sync_started_at is None
    assert repo.sync_error == "stale sync recovered"


def test_sync_recovers_syncing_repo_with_missing_started_at(
    client: TestClient, session: Session
) -> None:
    repo = _repo(session, sync_status="syncing", sync_started_at=None)
    _login(client)
    assert _sync(client, repo).status_code == 400
    session.refresh(repo)
    assert repo.sync_status == "error"
    assert repo.sync_started_at is None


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


def test_backfill_sets_and_clears_sync_started_at(session: Session) -> None:
    from app.ingestion.backfill import BackfillService

    class _EmptyClient:
        def paginate(self, _path: str, params: dict[str, object] | None = None):
            return []

    repo = _repo(session)
    tenant_id = repo.tenant_id
    seen_started_at: list[datetime | None] = []
    original_flush = session.flush

    def _spy_flush(*args: object, **kwargs: object) -> None:
        if repo.__dict__.get("sync_status") == "syncing" and not seen_started_at:
            seen_started_at.append(repo.__dict__.get("sync_started_at"))
        original_flush(*args, **kwargs)

    session.flush = _spy_flush  # type: ignore[method-assign]
    try:
        result = BackfillService(session, _EmptyClient(), tenant_id=tenant_id, repo=repo).run()
    finally:
        session.flush = original_flush  # type: ignore[method-assign]

    assert result.status == "ready"
    assert len(seen_started_at) == 1 and seen_started_at[0] is not None
    session.refresh(repo)
    assert repo.sync_started_at is None


def test_sync_cooldown_disabled_with_zero(client: TestClient, session: Session) -> None:
    repo = _repo(session, last_synced_at=datetime.now(UTC))
    _login(client)
    assert _sync(client, repo).status_code == 400
