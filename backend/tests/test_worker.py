"""Webhook worker: core processing, enqueue path, inline fallback (#38)."""

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.ingestion.processor import process_raw_event
from app.models import Installation, Issue, PullRequest, RawEvent, Repository, Tenant


def _seed(session: Session, slug: str = "worker-test") -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=777, account_login="duyendojhs"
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
    return tenant, repo


def _issue_payload(**overrides: object) -> dict:
    payload = {
        "id": 4001,
        "number": 9,
        "title": "Worker issue",
        "state": "open",
        "user": {"login": "alice"},
        "assignees": [],
        "labels": [{"name": "bug"}],
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-02T00:00:00Z",
        "closed_at": None,
    }
    payload.update(overrides)
    return payload


def _pr_payload(**overrides: object) -> dict:
    payload = {
        "id": 4002,
        "number": 10,
        "title": "Worker PR",
        "state": "open",
        "user": {"login": "alice"},
        "base": {"ref": "main"},
        "head": {"ref": "fix/worker", "sha": "e" * 40},
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-02T00:00:00Z",
    }
    payload.update(overrides)
    return payload


def _raw_event(
    tenant_id: object, repo_id: object, event_type: str, payload: dict, delivery: str
) -> RawEvent:
    return RawEvent(
        tenant_id=tenant_id,  # type: ignore[arg-type]
        repo_id=repo_id,  # type: ignore[arg-type]
        delivery_id=delivery,
        event_type=event_type,
        payload_json=payload,
        payload_hash="x" * 64,
    )


def test_process_issues_event_upserts_and_marks_processed(session: Session) -> None:
    tenant, repo = _seed(session)
    event = _raw_event(
        tenant.id, repo.id, "issues", {"issue": _issue_payload()}, "d-issues"
    )
    session.add(event)
    session.commit()

    result = process_raw_event(session, event)
    session.commit()

    assert result == "issue_upserted"
    assert event.processed_at is not None
    rows = session.exec(select(Issue)).all()
    assert len(rows) == 1
    assert rows[0].github_id == 4001

    # Re-processing is an idempotent upsert, not a duplicate row.
    assert process_raw_event(session, event) == "issue_upserted"
    session.commit()
    assert len(session.exec(select(Issue)).all()) == 1


def test_process_pull_request_event_upserts(session: Session) -> None:
    tenant, repo = _seed(session)
    event = _raw_event(
        tenant.id, repo.id, "pull_request", {"pull_request": _pr_payload()}, "d-pr"
    )
    session.add(event)
    session.commit()

    assert process_raw_event(session, event) == "pull_request_upserted"
    session.commit()
    rows = session.exec(select(PullRequest)).all()
    assert len(rows) == 1
    assert rows[0].ai_signal is False


def test_process_pr_inside_issues_event_skips_issue_row(session: Session) -> None:
    tenant, repo = _seed(session)
    payload = _issue_payload(pull_request={"url": "https://example.invalid/pr/10"})
    event = _raw_event(tenant.id, repo.id, "issues", {"issue": payload}, "d-pr-in-issues")
    session.add(event)
    session.commit()

    assert process_raw_event(session, event) == "pull_request_in_issues_skipped"
    session.commit()
    assert session.exec(select(Issue)).all() == []


def test_process_event_without_repo_is_skipped(session: Session) -> None:
    tenant, _repo = _seed(session)
    event = _raw_event(tenant.id, None, "issues", {"issue": _issue_payload()}, "d-norepo")
    session.add(event)
    session.commit()

    assert process_raw_event(session, event) == "skipped_no_repo"
    session.commit()
    assert event.processed_at is not None
    assert session.exec(select(Issue)).all() == []


def _signature(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _post_issue_event(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, delivery: str
) -> None:
    body = json.dumps(
        {
            "action": "opened",
            "installation": {"id": 777},
            "repository": {"id": 888, "full_name": "duyendojhs/SE2026-T07"},
            "issue": _issue_payload(),
        }
    ).encode()
    secret = "worker-test-secret"
    monkeypatch.setattr(settings, "github_webhook_secret", secret)
    response = client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery,
            "X-Hub-Signature-256": _signature(body, secret),
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}


def test_webhook_enqueue_success_defers_processing(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tenant, _repo = _seed(session, slug="worker-enqueue")
    queued: list[str] = []

    async def fake_enqueue(delivery_id: str) -> bool:
        queued.append(delivery_id)
        return True

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", fake_enqueue)
    _post_issue_event(client, monkeypatch, "delivery-enqueue")

    assert queued == ["delivery-enqueue"]
    events = session.exec(select(RawEvent)).all()
    assert len(events) == 1
    assert events[0].processed_at is None
    assert session.exec(select(Issue)).all() == []


def test_webhook_enqueue_failure_falls_back_inline(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(session, slug="worker-fallback")

    async def failing_enqueue(delivery_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", failing_enqueue)
    _post_issue_event(client, monkeypatch, "delivery-fallback")

    events = session.exec(select(RawEvent)).all()
    assert len(events) == 1
    assert events[0].processed_at is not None
    rows = session.exec(select(Issue)).all()
    assert len(rows) == 1
    assert rows[0].github_id == 4001
