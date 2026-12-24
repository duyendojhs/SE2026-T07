"""Webhook intake actor-filtering privacy tests (#177)."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion.retention import execute_member_purge
from app.models import (
    AuditLog,
    Installation,
    Issue,
    Member,
    ProcessedDelivery,
    RawEvent,
    Repository,
    Tenant,
)

_SECRET = "synthetic-webhook-privacy-secret"


def _sign(raw: bytes, secret: str = _SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def _assert_payload_hash_matches(ev: RawEvent) -> None:
    expected = hashlib.sha256(
        json.dumps(ev.payload_json, sort_keys=True, separators=(",", ":"), default=str).encode(
            "utf-8"
        )
    ).hexdigest()
    assert ev.payload_hash == expected


_REMAINING_ACTOR_LOCATIONS = (
    "member",
    "review.dismissed_by",
    "installation.suspended_by",
    "installation.account",
)


def _set_actor_location(payload: dict[str, Any], location: str, actor: dict[str, Any]) -> None:
    if location == "member":
        payload["member"] = actor
    elif location == "review.dismissed_by":
        payload["review"] = {"dismissed_by": actor}
    elif location == "installation.suspended_by":
        payload["installation"]["suspended_by"] = actor
    else:
        payload["installation"]["account"] = actor


def _actor_at_location(payload: dict[str, Any], location: str) -> Any:
    if location == "member":
        return payload["member"]
    if location == "review.dismissed_by":
        return payload["review"]["dismissed_by"]
    if location == "installation.suspended_by":
        return payload["installation"]["suspended_by"]
    return payload["installation"]["account"]


def _seed(
    session: Session,
    *,
    slug: str,
    install_id: int,
    repo_gh_id: int,
) -> tuple[Tenant, Repository, Member, Member]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.flush()
    install = Installation(tenant_id=tenant.id, installation_id=install_id, account_login="acme")
    session.add(install)
    session.flush()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=install.id,
        github_id=repo_gh_id,
        full_name=f"acme/{slug}",
    )
    alice = Member(
        tenant_id=tenant.id,
        github_id=9001,
        login="alice",
        display_name="Bob",
        role="owner",
        active=True,
    )
    bob = Member(
        tenant_id=tenant.id,
        github_id=9002,
        login="bob",
        role="member",
        active=True,
    )
    session.add_all([repo, alice, bob])
    session.flush()
    grant_consent(session, tenant.id, alice.id, "ingestion")
    grant_consent(session, tenant.id, bob.id, "ingestion")
    session.commit()
    return tenant, repo, alice, bob


async def _queued(_delivery_id: str) -> bool:
    return True


async def _inline(_delivery_id: str) -> bool:
    return False


@pytest.mark.parametrize("stage", ["pending", "purged"])
def test_webhook_intake_redacts_all_actors_before_raw_storage_when_queued(
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
) -> None:
    offset = 0 if stage == "pending" else 1
    tenant, repo, alice, _bob = _seed(
        session,
        slug=f"wh-intake-{stage}",
        install_id=8100 + offset,
        repo_gh_id=8200 + offset,
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    if stage == "purged":
        assert (
            execute_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=alice.id,
                require_withdrawn_ingestion=True,
            )[0]
            == "purged"
        )

    monkeypatch.setattr(settings, "github_webhook_secret", _SECRET)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _queued)

    alice_id = {"id": 9001, "login": "alice"}
    bob_id = {"id": 9002, "login": "bob"}
    cases: list[tuple[str, str, dict[str, Any]]] = [
        (
            "issues",
            f"wh-iss-{stage}",
            {
                "action": "closed",
                "installation": {"id": 8100 + offset},
                "repository": {"id": 8200 + offset, "owner": alice_id},
                "sender": alice_id,
                "issue": {
                    "id": 1001,
                    "number": 7,
                    "title": "Keep title",
                    "state": "closed",
                    "user": alice_id,
                    "closed_by": alice_id,
                    "assignee": {"login": "alice"},
                    "assignees": [alice_id, bob_id],
                    "milestone": {"number": 1, "title": "M1", "creator": alice_id},
                },
            },
        ),
        (
            "pull_request",
            f"wh-pr-{stage}",
            {
                "action": "review_requested",
                "installation": {"id": 8100 + offset},
                "repository": {"id": 8200 + offset},
                "sender": bob_id,
                "requested_reviewer": alice_id,
                "pull_request": {
                    "id": 1002,
                    "number": 8,
                    "user": bob_id,
                    "merged_by": alice_id,
                    "requested_reviewers": [alice_id, bob_id],
                    "assignees": [alice_id, bob_id],
                    "head": {"ref": "feat/x", "sha": "a" * 40, "user": alice_id},
                },
            },
        ),
        (
            "pull_request_review",
            f"wh-rev-{stage}",
            {
                "action": "submitted",
                "installation": {"id": 8100 + offset},
                "repository": {"id": 8200 + offset},
                "sender": alice_id,
                "review": {
                    "id": 3001,
                    "state": "APPROVED",
                    "user": {"login": "alice"},
                },
                "pull_request": {"id": 1002, "number": 8, "user": bob_id},
            },
        ),
        (
            "issue_comment",
            f"wh-cmt-{stage}",
            {
                "action": "created",
                "installation": {"id": 8100 + offset},
                "repository": {"id": 8200 + offset},
                "sender": {"login": "alice"},
                "comment": {
                    "id": 4001,
                    "body": "secret body",
                    "user": alice_id,
                },
                "issue": {"id": 1001, "number": 7, "user": bob_id},
            },
        ),
    ]

    for event_type, delivery_id, payload in cases:
        raw = json.dumps(payload).encode("utf-8")
        # Tampered signature fails before filtering; original signed bytes succeed.
        bad = client.post(
            "/api/v1/webhooks/github",
            content=raw,
            headers={
                "X-GitHub-Event": event_type,
                "X-GitHub-Delivery": delivery_id,
                "X-Hub-Signature-256": _sign(b"{}"),
            },
        )
        assert bad.status_code == 401
        ok = client.post(
            "/api/v1/webhooks/github",
            content=raw,
            headers={
                "X-GitHub-Event": event_type,
                "X-GitHub-Delivery": delivery_id,
                "X-Hub-Signature-256": _sign(raw),
            },
        )
        assert ok.status_code == 202
        assert ok.json() == {"status": "accepted"}

    session.expire_all()
    by_delivery = {
        ev.delivery_id: ev
        for ev in session.exec(select(RawEvent).where(RawEvent.repo_id == repo.id)).all()
    }
    assert set(by_delivery) == {d for _t, d, _p in cases}
    for ev in by_delivery.values():
        assert ev.processed_at is None
        assert "alice" not in json.dumps(ev.payload_json).lower()
        _assert_payload_hash_matches(ev)

    iss_ev = by_delivery[f"wh-iss-{stage}"].payload_json
    assert iss_ev["sender"] is None
    assert iss_ev["repository"]["owner"] is None
    assert iss_ev["issue"]["title"] == "Keep title"
    assert iss_ev["issue"]["user"] is None
    assert iss_ev["issue"]["closed_by"] == {}
    assert iss_ev["issue"]["assignee"] is None
    assert iss_ev["issue"]["assignees"] == [bob_id]
    assert iss_ev["issue"]["milestone"]["creator"] is None

    pr_ev = by_delivery[f"wh-pr-{stage}"].payload_json
    assert pr_ev["sender"] == bob_id
    assert pr_ev["requested_reviewer"] is None
    assert pr_ev["pull_request"]["user"] == bob_id
    assert pr_ev["pull_request"]["merged_by"] is None
    assert pr_ev["pull_request"]["requested_reviewers"] == [bob_id]
    assert pr_ev["pull_request"]["assignees"] == [bob_id]
    assert pr_ev["pull_request"]["head"]["user"] is None

    rev_ev = by_delivery[f"wh-rev-{stage}"].payload_json
    assert rev_ev["sender"] is None
    assert rev_ev["review"]["user"] is None
    assert rev_ev["review"]["state"] == "APPROVED"
    assert rev_ev["pull_request"]["user"] == bob_id

    cmt_ev = by_delivery[f"wh-cmt-{stage}"].payload_json
    assert cmt_ev["sender"] is None
    assert cmt_ev["comment"]["user"] is None
    assert "body" not in cmt_ev["comment"]
    assert cmt_ev["issue"]["user"] == bob_id


@pytest.mark.parametrize("stage", ["pending", "purged"])
@pytest.mark.parametrize("identity", ["github-id", "login-fallback"])
@pytest.mark.parametrize("location", _REMAINING_ACTOR_LOCATIONS)
def test_webhook_intake_redacts_each_remaining_actor_location(
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
    identity: str,
    location: str,
) -> None:
    tenant, _repo, alice, _bob = _seed(
        session,
        slug=f"wh-single-{location.replace('.', '-')}-{stage}-{identity}",
        install_id=8500,
        repo_gh_id=8600,
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    if stage == "purged":
        assert (
            execute_member_purge(
                session,
                tenant_id=tenant.id,
                member_id=alice.id,
                require_withdrawn_ingestion=True,
            )[0]
            == "purged"
        )

    monkeypatch.setattr(settings, "github_webhook_secret", _SECRET)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _queued)
    actor: dict[str, Any] = (
        {"id": 9001, "login": "alice"} if identity == "github-id" else {"login": "alice"}
    )
    if location == "installation.account":
        actor["type"] = "User"
    organization = {"id": 9001, "login": "alice", "type": "Organization"}
    payload: dict[str, Any] = {
        "action": "opened",
        "installation": {"id": 8500, "account": organization},
        "repository": {"id": 8600},
        "sender": {"id": 9002, "login": "bob"},
        "issue": {"id": 1001, "number": 7, "title": "Keep title", "state": "open"},
    }
    _set_actor_location(payload, location, actor)
    raw = json.dumps(payload).encode("utf-8")
    delivery_id = f"wh-single-{location.replace('.', '-')}-{stage}-{identity}"

    invalid_signature = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": _sign(b"{}"),
        },
    )
    assert invalid_signature.status_code == 401
    accepted = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": _sign(raw),
        },
    )
    assert accepted.status_code == 202

    ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == delivery_id)).one()
    assert _actor_at_location(ev.payload_json, location) is None
    assert ev.payload_json["sender"] == {"id": 9002, "login": "bob"}
    assert ev.payload_json["installation"]["id"] == 8500
    if location != "member":
        assert "member" not in ev.payload_json
    if location != "review.dismissed_by":
        assert "review" not in ev.payload_json
    if location != "installation.suspended_by":
        assert "suspended_by" not in ev.payload_json["installation"]
    if location != "installation.account":
        assert ev.payload_json["installation"]["account"] == organization
    assert ev.processed_at is None
    _assert_payload_hash_matches(ev)


def test_webhook_inline_closed_clears_without_sender_fallback_and_keeps_bob(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo, alice, _bob = _seed(
        session, slug="wh-inline-close", install_id=8301, repo_gh_id=8401
    )
    monkeypatch.setattr(settings, "github_webhook_secret", _SECRET)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _inline)

    alice_id = {"id": 9001, "login": "alice"}
    bob_id = {"id": 9002, "login": "bob"}
    opened = {
        "action": "opened",
        "installation": {"id": 8301},
        "repository": {"id": 8401},
        "sender": alice_id,
        "issue": {
            "id": 1001,
            "number": 7,
            "title": "Initial",
            "state": "open",
            "user": alice_id,
            "assignees": [alice_id, bob_id],
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z",
        },
    }
    raw_open = json.dumps(opened).encode()
    assert (
        client.post(
            "/api/v1/webhooks/github",
            content=raw_open,
            headers={
                "X-GitHub-Event": "issues",
                "X-GitHub-Delivery": "wh-open-1",
                "X-Hub-Signature-256": _sign(raw_open),
            },
        ).status_code
        == 202
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
        )[0]
        == "purged"
    )

    closed = {
        "action": "closed",
        "installation": {"id": 8301},
        "repository": {"id": 8401},
        "sender": alice_id,
        "issue": {
            "id": 1001,
            "number": 7,
            "title": "Closed",
            "state": "closed",
            "user": alice_id,
            "closed_by": alice_id,
            "assignees": [alice_id, bob_id],
            "created_at": "2026-10-01T00:00:00Z",
            "updated_at": "2026-10-03T00:00:00Z",
        },
    }
    raw_close = json.dumps(closed).encode()
    resp = client.post(
        "/api/v1/webhooks/github",
        content=raw_close,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "wh-close-1",
            "X-Hub-Signature-256": _sign(raw_close),
        },
    )
    assert resp.status_code == 202
    session.expire_all()
    row = session.exec(select(Issue).where(Issue.repo_id == repo.id)).one()
    assert row.state == "closed"
    assert row.author_login is None
    assert row.closed_by_login is None
    assert row.assignee_logins == ["bob"]
    ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == "wh-close-1")).one()
    assert "alice" not in json.dumps(ev.payload_json).lower()
    _assert_payload_hash_matches(ev)


def test_webhook_intake_key_error_fails_closed_without_storing_delivery(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo, alice, _bob = _seed(session, slug="wh-key-err", install_id=8501, repo_gh_id=8601)
    v1_secret = "synthetic-webhook-marker-v1-secret-32b"
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v1")
    monkeypatch.setattr(settings, "withdrawal_marker_hmac_secret", v1_secret)
    monkeypatch.setattr(settings, "withdrawal_marker_previous_secrets", None)
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
        )[0]
        == "purged"
    )

    # Rotate active key without retaining v1 -> login-only webhook must fail closed 503.
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "v2")
    monkeypatch.setattr(
        settings, "withdrawal_marker_hmac_secret", "synthetic-webhook-marker-v2-secret-32b"
    )
    monkeypatch.setattr(settings, "github_webhook_secret", _SECRET)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _queued)

    payload = {
        "action": "opened",
        "installation": {"id": 8501},
        "repository": {"id": 8601},
        "sender": {"login": "alice"},
        "issue": {"id": 1001, "number": 7, "title": "Fail closed", "user": {"login": "alice"}},
    }
    raw = json.dumps(payload).encode()
    res = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "wh-fail-closed",
            "X-Hub-Signature-256": _sign(raw),
        },
    )
    assert res.status_code == 503
    session.expire_all()
    assert (
        session.exec(select(RawEvent).where(RawEvent.delivery_id == "wh-fail-closed")).first()
        is None
    )
    assert session.get(ProcessedDelivery, "wh-fail-closed") is None
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id, AuditLog.action == "github.webhook"
            )
        ).first()
        is None
    )

    # Restore v1 in previous_secrets -> retry succeeds and redacts login-only Alice.
    monkeypatch.setattr(
        settings, "withdrawal_marker_previous_secrets", json.dumps({"v1": v1_secret})
    )
    retry = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "wh-fail-closed",
            "X-Hub-Signature-256": _sign(raw),
        },
    )
    assert retry.status_code == 202
    assert retry.json() == {"status": "accepted"}
    session.expire_all()
    ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == "wh-fail-closed")).one()
    assert "alice" not in json.dumps(ev.payload_json).lower()
    _assert_payload_hash_matches(ev)
    assert session.exec(select(Repository).where(Repository.id == repo.id)).one().id == repo.id


def test_webhook_intake_id_precedence_and_tenant_isolation(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    t1, _r1, alice1, _bob1 = _seed(session, slug="wh-iso-t1", install_id=8701, repo_gh_id=8801)
    _t2, _r2, _alice2, _bob2 = _seed(session, slug="wh-iso-t2", install_id=8702, repo_gh_id=8802)
    other_alice = Member(
        tenant_id=t1.id, github_id=9100, login="alice-alt", role="member", active=True
    )
    session.add(other_alice)
    session.flush()
    grant_consent(session, t1.id, other_alice.id, "ingestion")
    withdraw_consent(session, t1.id, alice1.id, "ingestion")
    session.commit()
    assert (
        execute_member_purge(
            session, tenant_id=t1.id, member_id=alice1.id, require_withdrawn_ingestion=True
        )[0]
        == "purged"
    )
    monkeypatch.setattr(settings, "github_webhook_secret", _SECRET)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _queued)

    ext_payload = {
        "action": "opened",
        "installation": {"id": 8701},
        "repository": {"id": 8801},
        "sender": {"id": 9100, "login": "alice"},
        "issue": {
            "id": 1001,
            "number": 7,
            "user": {"id": 9100, "login": "alice"},
            "assignees": [{"id": 9100, "login": "alice"}, {"id": 9001, "login": "alice"}],
        },
    }
    t2_payload = {
        "action": "opened",
        "installation": {"id": 8702},
        "repository": {"id": 8802},
        "sender": {"id": 9001, "login": "alice"},
        "issue": {"id": 1002, "number": 8, "user": {"id": 9001, "login": "alice"}},
    }
    for delivery, payload in [("wh-ext-1", ext_payload), ("wh-t2-1", t2_payload)]:
        raw = json.dumps(payload).encode()
        assert (
            client.post(
                "/api/v1/webhooks/github",
                content=raw,
                headers={
                    "X-GitHub-Event": "issues",
                    "X-GitHub-Delivery": delivery,
                    "X-Hub-Signature-256": _sign(raw),
                },
            ).status_code
            == 202
        )

    session.expire_all()
    ext_ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == "wh-ext-1")).one()
    assert ext_ev.payload_json["sender"] == {"id": 9100, "login": "alice"}
    assert ext_ev.payload_json["issue"]["user"] == {"id": 9100, "login": "alice"}
    assert ext_ev.payload_json["issue"]["assignees"] == [{"id": 9100, "login": "alice"}]

    t2_ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == "wh-t2-1")).one()
    assert t2_ev.payload_json["sender"] == {"id": 9001, "login": "alice"}
    assert t2_ev.payload_json["issue"]["user"] == {"id": 9001, "login": "alice"}
