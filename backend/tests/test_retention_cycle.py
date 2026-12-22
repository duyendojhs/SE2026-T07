"""Regression tests for repeat ingestion withdrawal without fresh sign-in (#177)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session, select
from test_consents_api import _login, _seed_member, _seed_tenant

from app import worker
from app.core.config import settings
from app.ingestion.backfill import BackfillService
from app.ingestion.retention import execute_member_purge
from app.models import (
    AuditLog,
    Comment,
    Commit,
    Consent,
    Issue,
    Member,
    PullRequest,
    RawEvent,
    Review,
    WithdrawalLoginMarker,
)

_WEBHOOK_SECRET = "synthetic-cycle-secret"
_CONSENTS_URL = "/api/v1/tenants/consent-test/me/consents"


def _sign(body: bytes, secret: str = _WEBHOOK_SECRET) -> str:
    return (
        "sha256="
        + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    )


def _post_webhook(
    client: TestClient,
    *,
    event: str,
    delivery_id: str,
    payload: dict[str, object],
) -> None:
    raw = json.dumps(payload).encode("utf-8")
    resp = client.post(
        "/api/v1/webhooks/github",
        content=raw,
        headers={
            "X-Hub-Signature-256": _sign(raw),
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery_id,
        },
    )
    assert resp.status_code == 202


class _CycleBackfillClient:
    """Minimal offline client returning cycle-2 activity with trusted IDs."""

    def __init__(self) -> None:
        self.alice = {"id": 9001, "login": "alice"}
        self.bob = {"id": 9002, "login": "bob"}

    def paginate(self, path: str, params: dict[str, object] | None = None):  # type: ignore[no-untyped-def]
        del params
        if path.endswith("/pulls"):
            yield [
                {
                    "id": 2001,
                    "number": 11,
                    "title": "Cycle 2 PR",
                    "state": "open",
                    "user": self.alice,
                    "created_at": "2026-10-01T00:00:00Z",
                    "updated_at": "2026-10-02T00:00:00Z",
                }
            ]
        elif path.endswith("/pulls/11/reviews"):
            yield [
                {
                    "id": 3001,
                    "user": self.alice,
                    "state": "APPROVED",
                    "submitted_at": "2026-10-02T01:00:00Z",
                },
                {
                    "id": 3002,
                    "user": self.bob,
                    "state": "COMMENTED",
                    "submitted_at": "2026-10-02T02:00:00Z",
                },
            ]
        elif path.endswith("/issues/11/comments"):
            yield [
                {
                    "id": 4001,
                    "user": self.alice,
                    "body": "cycle 2 comment",
                    "created_at": "2026-10-02T03:00:00Z",
                    "updated_at": "2026-10-02T03:00:00Z",
                },
                {
                    "id": 4002,
                    "user": self.bob,
                    "body": "bob comment",
                    "created_at": "2026-10-02T04:00:00Z",
                    "updated_at": "2026-10-02T04:00:00Z",
                },
            ]
        elif path.endswith("/commits"):
            yield [
                {
                    "sha": "c" * 40,
                    "author": self.alice,
                    "commit": {
                        "message": "feat: cycle 2 commit",
                        "author": {
                            "name": "Alice",
                            "date": "2026-10-02T05:00:00Z",
                        },
                    },
                },
                {
                    "sha": "d" * 40,
                    "author": self.bob,
                    "commit": {
                        "message": "feat: bob commit",
                        "author": {
                            "name": "Bob",
                            "date": "2026-10-02T06:00:00Z",
                        },
                    },
                },
            ]
        else:
            return


def test_repeat_withdrawal_without_relogin_purges_signed_issue_activity(
    client: TestClient,
    session: Session,
    engine: Engine,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    """Ported test_signed[cycle]: grant -> withdraw -> re-grant -> webhook -> withdraw."""
    tenant, _repo = _seed_tenant(session)
    member = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner")

    async def inline(*_args: object) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", inline)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", inline)
    monkeypatch.setattr(settings, "github_webhook_secret", _WEBHOOK_SECRET)

    # Cycle 1: grant and withdraw so member.login becomes the withdrawn placeholder.
    assert client.post(_CONSENTS_URL, json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()
    refreshed_member = session.get(Member, member.id)
    assert refreshed_member is not None
    assert refreshed_member.login.startswith("withdrawn-")
    assert refreshed_member.active is False
    markers_after_c1 = session.exec(
        select(WithdrawalLoginMarker).where(
            WithdrawalLoginMarker.tenant_id == tenant.id,
            WithdrawalLoginMarker.member_id == member.id,
        )
    ).all()
    assert len(markers_after_c1) == 1

    # Re-grant WITHOUT signing in again and deliver signed issue activity.
    assert client.post(_CONSENTS_URL, json={"scope": "a"}).json()["changed"] is True
    alice = {"id": 9001, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    _post_webhook(
        client,
        event="issues",
        delivery_id="cycle-2-issue-closed",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": alice,
            "issue": {
                "id": 1001,
                "number": 7,
                "title": "Cycle 2 issue",
                "state": "closed",
                "user": alice,
                "closed_by": alice,
                "assignees": [alice, bob],
            },
        },
    )

    # Re-granted activity must be visible before the second withdrawal.
    session.expire_all()
    issue_before = session.exec(select(Issue).where(Issue.github_id == 1001)).one()
    assert (
        issue_before.author_login,
        issue_before.closed_by_login,
        issue_before.assignee_logins,
    ) == ("alice", "alice", ["alice", "bob"])

    # Second withdrawal WITHOUT fresh sign-in clears proven withdrawn roles only.
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()
    issue_after = session.exec(select(Issue).where(Issue.github_id == 1001)).one()
    assert (
        issue_after.author_login,
        issue_after.closed_by_login,
        issue_after.assignee_logins,
    ) == (None, None, ["bob"])
    assert issue_after.state == "closed"
    assert issue_after.title == "Cycle 2 issue"

    consents = session.exec(
        select(Consent)
        .where(Consent.tenant_id == tenant.id, Consent.member_id == member.id)
        .order_by(Consent.granted_at)  # type: ignore[arg-type]
    ).all()
    assert len(consents) == 2
    assert all(c.withdrawn_at is not None and c.purged_at is not None for c in consents)

    purge_audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert len(purge_audits) == 2

    # Stale worker job targeting cycle-2 consent must be skipped with no duplicate audit.
    monkeypatch.setattr(worker, "engine", engine)
    asyncio.run(
        worker.purge_member_job(
            {}, str(tenant.id), str(member.id), str(consents[1].id)
        )
    )
    session.expire_all()
    assert (
        len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
        )
        == 2
    )


def test_repeat_withdrawal_purges_pr_review_comment_commit_and_keeps_bob(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    tenant, repo = _seed_tenant(session)
    member = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner")

    async def inline(*_args: object) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", inline)

    assert client.post(_CONSENTS_URL, json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    assert client.post(_CONSENTS_URL, json={"scope": "a"}).json()["changed"] is True

    service = BackfillService(
        session, _CycleBackfillClient(), tenant_id=tenant.id, repo=repo
    )
    assert service.run().status == "ready"
    session.expire_all()

    assert session.exec(select(PullRequest)).one().author_login == "alice"
    reviews_before = {r.github_id: r.reviewer_login for r in session.exec(select(Review)).all()}
    assert reviews_before == {3001: "alice", 3002: "bob"}
    comments_before = {c.github_id: c.author_login for c in session.exec(select(Comment)).all()}
    assert comments_before == {4001: "alice", 4002: "bob"}
    commits_before = {c.sha: c.author_login for c in session.exec(select(Commit)).all()}
    assert commits_before == {"c" * 40: "alice", "d" * 40: "bob"}

    # Second withdrawal without sign-in clears Alice across every activity model.
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()

    assert session.exec(select(PullRequest)).one().author_login is None
    reviews_after = {r.github_id: r.reviewer_login for r in session.exec(select(Review)).all()}
    assert reviews_after == {3001: None, 3002: "bob"}
    comments_after = {c.github_id: c.author_login for c in session.exec(select(Comment)).all()}
    assert comments_after == {4001: None, 4002: "bob"}
    commits_after = {c.sha: c.author_login for c in session.exec(select(Commit)).all()}
    assert commits_after == {"c" * 40: None, "d" * 40: "bob"}

    # Re-running purge on already-purged rows is a no-op.
    status, _counts = execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=member.id,
        require_withdrawn_ingestion=True,
    )
    assert status == "skipped_already_purged"
    # Surviving RawEvent count unchanged by purge.
    assert len(session.exec(select(RawEvent).where(RawEvent.tenant_id == tenant.id)).all()) >= 4
    # Aggregates / timestamps remain intact.
    pr = session.exec(select(PullRequest)).one()
    assert pr.created_at.replace(tzinfo=UTC) == datetime(2026, 10, 1, 0, 0, tzinfo=UTC)
