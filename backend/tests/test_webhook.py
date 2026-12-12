import hashlib
import hmac
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.models import Installation, RawEvent, Repository, Tenant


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


def test_webhook_rejects_bad_signature(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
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


