import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.models import Installation, Issue, RawEvent, Repository, Tenant


def _signature(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_webhook_deduplicates_and_strips_content(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(slug="webhook-test", name="Webhook Test")
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id,
        installation_id=777,
        account_login="duyendojhs",
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=888,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()

    payload = {
        "action": "opened",
        "installation": {"id": 777},
        "repository": {"id": 888, "full_name": "duyendojhs/SE2026-T07"},
        "issue": {
            "number": 1,
            "title": "metadata",
            "body": "must not be stored",
            "patch": "must not be stored",
            "authorization": "Bearer secret",
            "token": "secret",
        },
    }
    body = json.dumps(payload).encode()
    secret = "test-webhook-secret"
    monkeypatch.setattr(settings, "github_webhook_secret", secret)
    headers = {
        "X-GitHub-Event": "issues",
        "X-GitHub-Delivery": "delivery-1",
        "X-Hub-Signature-256": _signature(body, secret),
        "Content-Type": "application/json",
    }

    first = client.post("/api/v1/webhooks/github", content=body, headers=headers)
    second = client.post("/api/v1/webhooks/github", content=body, headers=headers)

    assert first.status_code == 202
    assert first.json() == {"status": "accepted"}
    assert second.status_code == 202
    assert second.json() == {"status": "duplicate"}
    events = session.exec(select(RawEvent)).all()
    assert len(events) == 1
    assert "body" not in events[0].payload_json["issue"]
    assert "patch" not in events[0].payload_json["issue"]
    assert "authorization" not in events[0].payload_json["issue"]
    assert "token" not in events[0].payload_json["issue"]


def test_webhook_rejects_bad_signature(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "github_webhook_secret", "test-secret")
    response = client.post(
        "/api/v1/webhooks/github",
        content=b"{}",
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "delivery-bad",
            "X-Hub-Signature-256": "sha256=bad",
        },
    )

    assert response.status_code == 401


def test_fixture_webhook_events_are_verified_and_stored_offline(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(slug="webhook-fixtures", name="Webhook Fixtures")
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=777, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    session.add(
        Repository(
            tenant_id=tenant.id,
            installation_id=installation.id,
            github_id=888,
            full_name="duyendojhs/SE2026-T07",
        )
    )
    session.commit()
    monkeypatch.setattr(settings, "github_webhook_secret", "fixture-webhook-secret")
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", lambda _delivery: _true())

    fixture_path = Path(__file__).parent / "mocks" / "webhook_events_mock.json"
    fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))["events"]
    for fixture in fixtures:
        body = json.dumps(fixture["payload"]).encode()
        response = client.post(
            "/api/v1/webhooks/github",
            content=body,
            headers={
                "X-GitHub-Event": fixture["event"],
                "X-GitHub-Delivery": fixture["delivery"],
                "X-Hub-Signature-256": _signature(body, "fixture-webhook-secret"),
            },
        )
        assert response.status_code == 202
        assert response.json() == {"status": "accepted"}

    stored = session.exec(select(RawEvent)).all()
    assert {event.event_type for event in stored} == {"issues", "pull_request"}


def test_adversarial_webhook_fixture_is_stripped_before_storage(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant = Tenant(slug="webhook-adversarial", name="Webhook Adversarial")
    session.add(tenant)
    session.commit()
    session.add(Installation(tenant_id=tenant.id, installation_id=777, account_login="fixture"))
    session.commit()
    monkeypatch.setattr(settings, "github_webhook_secret", "fixture-webhook-secret")
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", lambda _delivery: _true())

    fixture_path = Path(__file__).parent / "fixtures" / "adversarial" / "webhook_content.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    body = json.dumps(fixture["payload"]).encode()
    response = client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={
            "X-GitHub-Event": fixture["event"],
            "X-GitHub-Delivery": fixture["delivery"],
            "X-Hub-Signature-256": _signature(body, "fixture-webhook-secret"),
        },
    )

    assert response.status_code == 202
    event = session.exec(select(RawEvent)).one()
    issue = event.payload_json["issue"]
    assert {"body", "patch", "diff_hunk"}.isdisjoint(issue)
    encoded = json.dumps(event.payload_json)
    assert "INVENTED_BODY_SENTINEL_7F31" not in encoded
    assert "INVENTED_PATCH_SENTINEL_3B92" not in encoded
    assert "INVENTED_DIFF_HUNK_SENTINEL_A815" not in encoded


async def _true() -> bool:
    return True


def _seed_webhook_repo(
    session: Session, slug: str = "partial-actor-test"
) -> tuple[Tenant, Repository]:
    from app.consents.service import grant_consent
    from app.models import Member

    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    install = Installation(tenant_id=tenant.id, installation_id=9801, account_login="acme")
    session.add(install)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=install.id,
        github_id=9802,
        full_name="acme/partial-actors",
    )
    session.add(repo)
    session.flush()
    for gh_id, login in ((9001, "alice"), (9002, "bob")):
        m = Member(
            tenant_id=tenant.id,
            github_id=gh_id,
            login=login,
            role="member",
            active=True,
        )
        session.add(m)
        session.flush()
        grant_consent(session, tenant.id, m.id, "ingestion")
    session.commit()
    return tenant, repo


def _process_issue_event(
    session: Session,
    tenant: Tenant,
    repo: Repository,
    delivery_id: str,
    action: str,
    issue_fields: dict[str, object],
    *,
    include_sender: bool = False,
    sender: object = None,
) -> Issue:
    from app.ingestion.processor import process_raw_event

    payload: dict[str, object] = {
        "action": action,
        "issue": {
            "id": 123,
            "number": 1,
            "title": "t",
            "state": "open" if action == "reopened" else "closed",
            **issue_fields,
        },
    }
    if include_sender:
        payload["sender"] = sender
    ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id=delivery_id,
        event_type="issues",
        payload_json=payload,
        payload_hash=hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
    )
    session.add(ev)
    session.commit()
    assert process_raw_event(session, ev) == "issue_upserted"
    session.commit()
    session.expire_all()
    return session.exec(select(Issue).where(Issue.github_id == 123)).one()


def test_partial_issue_update_preserves_unrelated_actors_and_handles_explicit_clear(
    session: Session,
) -> None:
    tenant, repo = _seed_webhook_repo(session)
    alice = {"login": "alice", "id": 9001}
    bob = {"login": "bob", "id": 9002}

    # Initial close: sender (alice) takes precedence over closed_by (bob).
    issue = _process_issue_event(
        session,
        tenant,
        repo,
        "d-close-1",
        "closed",
        {"user": bob, "assignees": [bob], "closed_by": bob},
        include_sender=True,
        sender=alice,
    )
    assert (issue.author_login, issue.assignee_logins, issue.closed_by_login) == (
        "bob",
        ["bob"],
        "alice",
    )

    # Partial labeled update omits user, assignees, closed_by -> preserve all.
    issue = _process_issue_event(
        session,
        tenant,
        repo,
        "d-label",
        "labeled",
        {},
        include_sender=True,
        sender=bob,
    )
    assert (issue.author_login, issue.assignee_logins, issue.closed_by_login) == (
        "bob",
        ["bob"],
        "alice",
    )

    # Explicit empty assignees array unassigns without touching author or closer.
    issue = _process_issue_event(
        session,
        tenant,
        repo,
        "d-unassign",
        "unassigned",
        {"assignees": []},
        include_sender=True,
        sender=bob,
    )
    assert (issue.author_login, issue.assignee_logins, issue.closed_by_login) == (
        "bob",
        [],
        "alice",
    )

    # Re-assign bob then reopen -> closer cleared, author and assignees preserved.
    _process_issue_event(
        session,
        tenant,
        repo,
        "d-assign",
        "assigned",
        {"assignees": [bob]},
        include_sender=True,
        sender=bob,
    )
    issue = _process_issue_event(
        session,
        tenant,
        repo,
        "d-reopen",
        "reopened",
        {},
        include_sender=True,
        sender=bob,
    )
    assert (issue.author_login, issue.assignee_logins, issue.closed_by_login) == (
        "bob",
        ["bob"],
        None,
    )

    # Close with sender ABSENT falls back to closed_by.
    issue = _process_issue_event(
        session,
        tenant,
        repo,
        "d-close-no-sender",
        "closed",
        {"user": bob, "assignees": [bob], "closed_by": bob},
        include_sender=False,
    )
    assert (issue.author_login, issue.assignee_logins, issue.closed_by_login) == (
        "bob",
        ["bob"],
        "bob",
    )

    # Redacted closer object ({}) on a later event clears closer attribution.
    issue = _process_issue_event(
        session,
        tenant,
        repo,
        "d-label-redacted-closer",
        "labeled",
        {"closed_by": {}},
        include_sender=True,
        sender=bob,
    )
    assert (issue.author_login, issue.assignee_logins, issue.closed_by_login) == (
        "bob",
        ["bob"],
        None,
    )


@pytest.mark.parametrize("redacted_sender", [None, {}, {"id": 9001}])
def test_redacted_sender_on_close_never_falls_back_to_closed_by_or_existing(
    session: Session,
    redacted_sender: object,
) -> None:
    tenant, repo = _seed_webhook_repo(session, slug="redacted-sender-test")
    bob = {"login": "bob", "id": 9002}

    issue = _process_issue_event(
        session,
        tenant,
        repo,
        "d-seed",
        "closed",
        {"user": bob, "assignees": [bob], "closed_by": bob},
        include_sender=True,
        sender=bob,
    )
    assert issue.closed_by_login == "bob"

    issue = _process_issue_event(
        session,
        tenant,
        repo,
        "d-redacted-close",
        "closed",
        {"user": bob, "assignees": [bob], "closed_by": bob},
        include_sender=True,
        sender=redacted_sender,
    )
    assert (issue.author_login, issue.assignee_logins, issue.closed_by_login) == (
        "bob",
        ["bob"],
        None,
    )


def test_replay_of_redacted_issue_event_clears_actors_without_fallback(
    session: Session,
) -> None:
    from app.ingestion.processor import process_raw_event

    tenant, repo = _seed_webhook_repo(session, slug="replay-redacted-test")
    bob = {"login": "bob", "id": 9002}

    _process_issue_event(
        session,
        tenant,
        repo,
        "d-initial",
        "closed",
        {"user": bob, "assignees": [bob], "closed_by": bob},
        include_sender=True,
        sender=bob,
    )
    # Replay a redacted closed event where user, closed_by are explicitly None
    # and sender is absent; author and closer must clear, bob stays assigned.
    redacted_payload = {
        "action": "closed",
        "issue": {
            "id": 123,
            "number": 1,
            "title": "t",
            "state": "closed",
            "user": None,
            "closed_by": None,
            "assignees": [{}, bob],
        },
    }
    ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="d-replay-redacted",
        event_type="issues",
        payload_json=redacted_payload,
        payload_hash="r" * 64,
    )
    session.add(ev)
    session.commit()
    assert process_raw_event(session, ev) == "issue_upserted"
    session.commit()
    session.expire_all()
    issue = session.exec(select(Issue).where(Issue.github_id == 123)).one()
    assert (issue.author_login, issue.assignee_logins, issue.closed_by_login) == (
        None,
        ["bob"],
        None,
    )


def test_partial_pull_request_update_preserves_existing_author(session: Session) -> None:
    from app.ingestion.processor import process_raw_event
    from app.models import PullRequest

    tenant, repo = _seed_webhook_repo(session, slug="partial-pr-test")
    full_ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="pr-1",
        event_type="pull_request",
        payload_json={
            "action": "opened",
            "pull_request": {
                "id": 555,
                "number": 9,
                "title": "PR",
                "state": "open",
                "user": {"login": "bob", "id": 9002},
                "created_at": "2026-12-01T00:00:00Z",
                "updated_at": "2026-12-01T00:00:00Z",
            },
        },
        payload_hash="p" * 64,
    )
    partial_ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="pr-2",
        event_type="pull_request",
        payload_json={
            "action": "labeled",
            "pull_request": {
                "id": 555,
                "number": 9,
                "title": "PR",
                "state": "open",
                "updated_at": "2026-12-02T00:00:00Z",
            },
        },
        payload_hash="q" * 64,
    )
    session.add_all([full_ev, partial_ev])
    session.commit()
    assert process_raw_event(session, full_ev) == "pull_request_upserted"
    session.commit()
    assert process_raw_event(session, partial_ev) == "pull_request_upserted"
    session.commit()
    session.expire_all()
    pr = session.exec(select(PullRequest).where(PullRequest.github_id == 555)).one()
    assert pr.author_login == "bob"

    redacted_ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="pr-3",
        event_type="pull_request",
        payload_json={
            "action": "edited",
            "pull_request": {
                "id": 555,
                "number": 9,
                "title": "PR",
                "state": "open",
                "user": None,
                "updated_at": "2026-12-03T00:00:00Z",
            },
        },
        payload_hash="s" * 64,
    )
    session.add(redacted_ev)
    session.commit()
    assert process_raw_event(session, redacted_ev) == "pull_request_upserted"
    session.commit()
    session.expire_all()
    pr = session.exec(select(PullRequest).where(PullRequest.github_id == 555)).one()
    assert pr.author_login is None


def test_pull_request_webhook_clears_ai_signal_without_unanimous_consent(
    session: Session,
) -> None:
    from app.ingestion.processor import process_raw_event
    from app.models import PullRequest

    tenant, repo = _seed_webhook_repo(session)
    # Neither member has granted scope "ai_signal" (c).
    ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="pr-ai-no-consent",
        event_type="pull_request",
        payload_json={
            "action": "opened",
            "pull_request": {
                "id": 777,
                "number": 12,
                "title": "AI branch PR",
                "state": "open",
                "user": {"login": "alice", "id": 9001},
                "head": {"ref": "copilot/fix-bug", "sha": "abc123"},
                "base": {"ref": "main"},
                "created_at": "2026-12-01T00:00:00Z",
                "updated_at": "2026-12-01T00:00:00Z",
            },
        },
        payload_hash="a" * 64,
    )
    session.add(ev)
    session.commit()
    assert process_raw_event(session, ev) == "pull_request_upserted"
    session.commit()
    session.expire_all()
    pr = session.exec(select(PullRequest).where(PullRequest.github_id == 777)).one()
    assert pr.ai_signal is False
    assert pr.ai_signal_reason is None
