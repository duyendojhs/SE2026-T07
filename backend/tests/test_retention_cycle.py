"""Regression tests for repeat ingestion withdrawal without fresh sign-in (#177)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlmodel import Session, select
from test_consents_api import _login, _seed_member, _seed_tenant
from test_retention_postgres import (  # noqa: F401
    _wait_for_blocker,
    pg_engine,
)

from app import worker
from app.audit.service import AuditService
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_INGESTION,
    grant_consent,
    lock_member,
    lock_tenants,
    withdraw_consent,
)
from app.core.config import settings
from app.ingestion.backfill import BackfillService
from app.ingestion.retention import execute_member_purge, run_retention
from app.models import (
    AuditLog,
    Comment,
    Commit,
    Consent,
    Installation,
    Issue,
    Member,
    PullRequest,
    RawEvent,
    Repository,
    Review,
    Tenant,
    WithdrawalLoginMarker,
)

_WEBHOOK_SECRET = "synthetic-cycle-secret"
_CONSENTS_URL = "/api/v1/tenants/consent-test/me/consents"


def _sign(body: bytes, secret: str = _WEBHOOK_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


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
    bob_member = _seed_member(session, tenant, 9002, "bob")
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=bob_member.id,
            scope_item=SCOPE_INGESTION,
            consent_version=CONSENT_VERSION,
        )
    )
    session.commit()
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
    asyncio.run(worker.purge_member_job({}, str(tenant.id), str(member.id), str(consents[1].id)))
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
    bob_member = _seed_member(session, tenant, 9002, "bob")
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=bob_member.id,
            scope_item=SCOPE_INGESTION,
            consent_version=CONSENT_VERSION,
        )
    )
    session.commit()
    _login(client, 9001, "owner")

    async def inline(*_args: object) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", inline)

    assert client.post(_CONSENTS_URL, json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    assert client.post(_CONSENTS_URL, json={"scope": "a"}).json()["changed"] is True

    service = BackfillService(session, _CycleBackfillClient(), tenant_id=tenant.id, repo=repo)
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


def _seed_cycle2_member(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
    *,
    github_id: int = 9001,
    login: str = "alice",
    slug: str = "consent-test",
    installation_id: int = 9501,
    repo_github_id: int = 9502,
    full_name: str = "org/repo",
    display_name: str | None = None,
) -> tuple[Tenant, Repository, Member]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id,
        installation_id=installation_id,
        account_login=full_name.split("/", 1)[0],
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=repo_github_id,
        full_name=full_name,
    )
    session.add(repo)
    session.commit()
    member = _seed_member(session, tenant, github_id, login)
    if display_name is not None:
        member.display_name = display_name
        session.add(member)
        session.commit()
    _login(client, github_id, "owner", slug=slug)

    async def inline(*_args: object) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", inline)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", inline)
    monkeypatch.setattr(settings, "github_webhook_secret", _WEBHOOK_SECRET)

    base = f"/api/v1/tenants/{slug}/me/consents"
    assert client.post(base, json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/a/withdraw").json()["purge"] == "completed"
    assert client.post(base, json={"scope": "a"}).json()["changed"] is True
    session.expire_all()
    return tenant, repo, session.get(Member, member.id)  # type: ignore[return-value]


def _make_issue_row(
    tenant: Tenant,
    repo: Repository,
    *,
    github_id: int,
    number: int,
    author_login: str | None,
    closed_by_login: str | None,
    assignee_logins: list[str],
    state: str = "closed",
) -> Issue:
    now = datetime(2026, 10, 1, tzinfo=UTC)
    return Issue(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=github_id,
        number=number,
        title=f"Issue {number}",
        state=state,
        author_login=author_login,
        closed_by_login=closed_by_login,
        assignee_logins=assignee_logins,
        created_at=now,
        updated_at=now,
    )


_UNSET = object()


def _make_raw_issue_event(
    tenant: Tenant,
    repo: Repository,
    *,
    issue_id: int,
    number: int,
    action: str = "closed",
    sender: dict[str, object] | None,
    user: dict[str, object] | None,
    closed_by: dict[str, object] | None,
    assignees: list[dict[str, object]],
    received_at: datetime | None = None,
    processed_at: object = _UNSET,
    delivery_id: str = "raw",
) -> RawEvent:
    payload: dict[str, object] = {
        "action": action,
        "installation": {"id": 9501},
        "repository": {"id": 9502},
        "issue": {
            "id": issue_id,
            "number": number,
            "title": f"Issue {number}",
            "state": "closed" if action == "closed" else "open",
            "user": user,
            "closed_by": closed_by,
            "assignees": assignees,
        },
    }
    if sender is not None:
        payload["sender"] = sender
    ts = received_at or datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
    effective_processed = ts if processed_at is _UNSET else processed_at
    return RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id=delivery_id,
        event_type="issues",
        payload_json=payload,
        payload_hash=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
        received_at=ts,
        processed_at=effective_processed,  # type: ignore[arg-type]
    )


def test_repeat_withdrawal_preserves_distinct_id_sharing_login(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    tenant, repo, _member = _seed_cycle2_member(client, session, monkeypatch, display_name="bob")
    alice = {"id": 9001, "login": "alice"}
    external_alice = {"id": 9100, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    for gh_id, login in ((9002, "bob"), (9100, "alice-alt")):
        m = _seed_member(session, tenant, gh_id, login)
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=m.id,
                scope_item=SCOPE_INGESTION,
                consent_version=CONSENT_VERSION,
            )
        )
    session.commit()

    # Issue 701: owned by withdrawn member 9001
    # Issue 702: owned by external account 9100 sharing login "alice"
    # Issue 703: mixed roles on the same issue (author=9001, closer=9100, both assigned)
    # Issue 704: deduplicated shared assignee login must NOT delete 9100
    _post_webhook(
        client,
        event="issues",
        delivery_id="shared-701",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": alice,
            "issue": {
                "id": 701,
                "number": 701,
                "title": "Member issue",
                "state": "closed",
                "user": alice,
                "closed_by": alice,
                "assignees": [alice, bob],
            },
        },
    )
    _post_webhook(
        client,
        event="issues",
        delivery_id="shared-702",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": external_alice,
            "issue": {
                "id": 702,
                "number": 702,
                "title": "External alice issue",
                "state": "closed",
                "user": external_alice,
                "closed_by": external_alice,
                "assignees": [external_alice, bob],
            },
        },
    )
    _post_webhook(
        client,
        event="issues",
        delivery_id="shared-703",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": external_alice,
            "issue": {
                "id": 703,
                "number": 703,
                "title": "Mixed role issue",
                "state": "closed",
                "user": alice,
                "closed_by": external_alice,
                "assignees": [alice, external_alice, bob],
            },
        },
    )
    session.add(
        _make_issue_row(
            tenant,
            repo,
            github_id=704,
            number=704,
            author_login="bob",
            closed_by_login="bob",
            assignee_logins=["alice", "bob"],
        )
    )
    session.add(
        _make_raw_issue_event(
            tenant,
            repo,
            issue_id=704,
            number=704,
            sender=bob,
            user=bob,
            closed_by=bob,
            assignees=[alice, external_alice, bob],
            delivery_id="shared-704",
        )
    )
    session.commit()

    # Queued/unapplied webhook targeting issue 702 must NOT override external 9100's
    # closer or assignee ownership before it is actually applied.
    async def queued(*_args: object, **_kwargs: object) -> bool:
        return True

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", queued)
    _post_webhook(
        client,
        event="issues",
        delivery_id="queued-702",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": alice,
            "issue": {
                "id": 702,
                "number": 702,
                "title": "External alice issue",
                "state": "closed",
                "user": external_alice,
                "closed_by": alice,
                "assignees": [alice, bob],
            },
        },
    )
    session.expire_all()
    assert (
        session.exec(select(RawEvent).where(RawEvent.delivery_id == "queued-702"))
        .one()
        .processed_at
        is None
    )

    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()
    by_id = {
        row.github_id: row
        for row in session.exec(select(Issue).where(Issue.tenant_id == tenant.id)).all()
    }
    assert (
        by_id[701].author_login,
        by_id[701].closed_by_login,
        by_id[701].assignee_logins,
    ) == (None, None, ["bob"])
    assert (
        by_id[702].author_login,
        by_id[702].closed_by_login,
        by_id[702].assignee_logins,
    ) == ("alice", "alice", ["alice", "bob"])
    assert (
        by_id[703].author_login,
        by_id[703].closed_by_login,
        by_id[703].assignee_logins,
    ) == (None, "alice", ["alice", "bob"])
    assert (
        by_id[704].author_login,
        by_id[704].closed_by_login,
        by_id[704].assignee_logins,
    ) == ("bob", "bob", ["alice", "bob"])


def test_first_withdrawal_preserves_distinct_id_sharing_login(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    """Trusted RawEvent IDs protect external 9100 even during cycle-1 purge."""
    tenant, _repo = _seed_tenant(session)
    _seed_member(session, tenant, 9001, "alice")
    for gh_id, login in ((9002, "bob"), (9100, "alice-alt")):
        m = _seed_member(session, tenant, gh_id, login)
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=m.id,
                scope_item=SCOPE_INGESTION,
                consent_version=CONSENT_VERSION,
            )
        )
    session.commit()
    _login(client, 9001, "owner")

    async def inline(*_args: object) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", inline)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", inline)
    monkeypatch.setattr(settings, "github_webhook_secret", _WEBHOOK_SECRET)

    assert client.post(_CONSENTS_URL, json={"scope": "a"}).json()["changed"] is True
    alice = {"id": 9001, "login": "alice"}
    external = {"id": 9100, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    _post_webhook(
        client,
        event="issues",
        delivery_id="c1-member",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": alice,
            "issue": {
                "id": 801,
                "number": 801,
                "title": "Member",
                "state": "closed",
                "user": alice,
                "closed_by": alice,
                "assignees": [alice, bob],
            },
        },
    )
    _post_webhook(
        client,
        event="issues",
        delivery_id="c1-external",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": external,
            "issue": {
                "id": 802,
                "number": 802,
                "title": "External",
                "state": "closed",
                "user": external,
                "closed_by": external,
                "assignees": [external, bob],
            },
        },
    )

    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()
    by_id = {
        row.github_id: row
        for row in session.exec(select(Issue).where(Issue.tenant_id == tenant.id)).all()
    }
    assert (
        by_id[801].author_login,
        by_id[801].closed_by_login,
        by_id[801].assignee_logins,
    ) == (None, None, ["bob"])
    assert (
        by_id[802].author_login,
        by_id[802].closed_by_login,
        by_id[802].assignee_logins,
    ) == ("alice", "alice", ["alice", "bob"])


def test_repeat_withdrawal_clears_renamed_user_and_keeps_other_id(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    tenant, _repo, _member = _seed_cycle2_member(client, session, monkeypatch)
    for gh_id, login in ((9002, "bob"), (9100, "alice-alt")):
        m = _seed_member(session, tenant, gh_id, login)
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=m.id,
                scope_item=SCOPE_INGESTION,
                consent_version=CONSENT_VERSION,
            )
        )
    session.commit()
    renamed = {"id": 9001, "login": "alice-new"}
    other = {"id": 9100, "login": "alice-new"}
    bob = {"id": 9002, "login": "bob"}
    _post_webhook(
        client,
        event="issues",
        delivery_id="renamed-9001",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": renamed,
            "issue": {
                "id": 901,
                "number": 901,
                "title": "Renamed member issue",
                "state": "closed",
                "user": renamed,
                "closed_by": renamed,
                "assignees": [renamed, bob],
            },
        },
    )
    _post_webhook(
        client,
        event="issues",
        delivery_id="renamed-9100",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": other,
            "issue": {
                "id": 902,
                "number": 902,
                "title": "Other account with renamed login",
                "state": "closed",
                "user": other,
                "closed_by": other,
                "assignees": [other, bob],
            },
        },
    )
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()
    by_id = {
        row.github_id: row
        for row in session.exec(select(Issue).where(Issue.tenant_id == tenant.id)).all()
    }
    assert (
        by_id[901].author_login,
        by_id[901].closed_by_login,
        by_id[901].assignee_logins,
    ) == (None, None, ["bob"])
    assert (
        by_id[902].author_login,
        by_id[902].closed_by_login,
        by_id[902].assignee_logins,
    ) == ("alice-new", "alice-new", ["alice-new", "bob"])


def test_repeat_withdrawal_reopened_then_reclosed_by_bob_keeps_bob(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    tenant, repo, _member = _seed_cycle2_member(client, session, monkeypatch)
    alice = {"id": 9001, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    t0 = datetime(2026, 10, 1, 10, 0, tzinfo=UTC)
    session.add(
        _make_issue_row(
            tenant,
            repo,
            github_id=951,
            number=951,
            author_login="alice",
            closed_by_login="bob",
            assignee_logins=["alice", "bob"],
        )
    )
    session.add_all(
        [
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=951,
                number=951,
                action="closed",
                sender=alice,
                user=alice,
                closed_by=alice,
                assignees=[alice, bob],
                received_at=t0,
                delivery_id="reopen-1",
            ),
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=951,
                number=951,
                action="reopened",
                sender=bob,
                user=alice,
                closed_by=None,
                assignees=[alice, bob],
                received_at=t0 + timedelta(minutes=5),
                delivery_id="reopen-2",
            ),
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=951,
                number=951,
                action="closed",
                sender=bob,
                user=alice,
                closed_by=bob,
                assignees=[alice, bob],
                received_at=t0 + timedelta(minutes=10),
                delivery_id="reopen-3",
            ),
        ]
    )
    session.commit()

    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()
    issue = session.exec(select(Issue).where(Issue.github_id == 951)).one()
    assert (issue.author_login, issue.closed_by_login, issue.assignee_logins) == (
        None,
        "bob",
        ["bob"],
    )


def test_repeat_withdrawal_respects_replay_order_and_preserves_backfill_evidence(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    """Replay order uses processed_at for webhooks while keeping backfill.* (processed_at=None)."""
    tenant, repo, _member = _seed_cycle2_member(client, session, monkeypatch)
    alice = {"id": 9001, "login": "alice"}
    external_alice = {"id": 9100, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    t0 = datetime(2026, 10, 1, 10, 0, tzinfo=UTC)

    # Issue 961: older webhook (received t0) replayed AFTER newer webhook (t0+10m).
    # Actual normalized state matches the replayed webhook (external closer & assignees).
    session.add(
        _make_issue_row(
            tenant,
            repo,
            github_id=961,
            number=961,
            author_login="alice",
            closed_by_login="alice",
            assignee_logins=["alice", "bob"],
        )
    )
    session.add_all(
        [
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=961,
                number=961,
                action="closed",
                sender=external_alice,
                user=external_alice,
                closed_by=external_alice,
                assignees=[external_alice, bob],
                received_at=t0,
                processed_at=t0 + timedelta(minutes=20),
                delivery_id="replay-older-applied-last",
            ),
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=961,
                number=961,
                action="closed",
                sender=alice,
                user=alice,
                closed_by=alice,
                assignees=[alice, bob],
                received_at=t0 + timedelta(minutes=10),
                processed_at=t0 + timedelta(minutes=10),
                delivery_id="replay-newer-applied-first",
            ),
        ]
    )

    # Issue 962: backfill.issue (processed_at=None) must still be honored.
    session.add(
        _make_issue_row(
            tenant,
            repo,
            github_id=962,
            number=962,
            author_login="alice",
            closed_by_login="alice",
            assignee_logins=["alice", "bob"],
        )
    )
    bf_payload = {
        "id": 962,
        "number": 962,
        "title": "Backfill issue",
        "state": "closed",
        "user": alice,
        "closed_by": alice,
        "assignees": [alice, bob],
    }
    session.add(
        RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            event_type="backfill.issue",
            payload_json=bf_payload,
            payload_hash=hashlib.sha256(
                json.dumps(bf_payload, sort_keys=True).encode()
            ).hexdigest(),
            received_at=t0 + timedelta(minutes=5),
            processed_at=None,
        )
    )

    # Issue 963: later applied webhook with ID-less sender clears stale closer ownership
    # from the prior trusted event so an unrelated closer is not wrongly attributed.
    session.add(
        _make_issue_row(
            tenant,
            repo,
            github_id=963,
            number=963,
            author_login="alice",
            closed_by_login="alice",
            assignee_logins=["alice", "bob"],
        )
    )
    session.add_all(
        [
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=963,
                number=963,
                action="closed",
                sender=alice,
                user=alice,
                closed_by=alice,
                assignees=[alice, bob],
                received_at=t0,
                processed_at=t0,
                delivery_id="stale-closer-1",
            ),
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=963,
                number=963,
                action="closed",
                sender={"login": "alice"},
                user=alice,
                closed_by={"login": "alice"},
                assignees=[alice, bob],
                received_at=t0 + timedelta(minutes=5),
                processed_at=t0 + timedelta(minutes=5),
                delivery_id="stale-closer-2-no-id",
            ),
        ]
    )

    # Issue 964: unapplied webhook (processed_at=None) must be ignored completely.
    session.add(
        _make_issue_row(
            tenant,
            repo,
            github_id=964,
            number=964,
            author_login="alice",
            closed_by_login="alice",
            assignee_logins=["alice", "bob"],
        )
    )
    session.add(
        _make_raw_issue_event(
            tenant,
            repo,
            issue_id=964,
            number=964,
            action="closed",
            sender=alice,
            user=alice,
            closed_by=alice,
            assignees=[alice, bob],
            received_at=t0 + timedelta(minutes=15),
            processed_at=None,
            delivery_id="unapplied-964",
        )
    )
    session.commit()

    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()
    by_id = {
        row.github_id: row
        for row in session.exec(select(Issue).where(Issue.tenant_id == tenant.id)).all()
    }
    assert (
        by_id[961].author_login,
        by_id[961].closed_by_login,
        by_id[961].assignee_logins,
    ) == ("alice", "alice", ["alice", "bob"])
    assert (
        by_id[962].author_login,
        by_id[962].closed_by_login,
        by_id[962].assignee_logins,
    ) == (None, None, ["bob"])
    assert (
        by_id[963].author_login,
        by_id[963].closed_by_login,
        by_id[963].assignee_logins,
    ) == (None, "alice", ["bob"])
    assert (
        by_id[964].author_login,
        by_id[964].closed_by_login,
        by_id[964].assignee_logins,
    ) == ("alice", "alice", ["alice", "bob"])


@pytest.mark.parametrize("mode", ["expired_31d", "missing_raw", "missing_id_only"])
def test_repeat_withdrawal_without_trusted_raw_evidence_never_guesses(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
    caplog: pytest.LogCaptureFixture,
    mode: str,
) -> None:
    """When RawEvent expired, is missing, or lacks GitHub IDs, never guess by login/HMAC."""
    tenant, repo, member = _seed_cycle2_member(client, session, monkeypatch)
    alice = {"id": 9001, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    session.add(
        _make_issue_row(
            tenant,
            repo,
            github_id=1101,
            number=1101,
            author_login="alice",
            closed_by_login="alice",
            assignee_logins=["alice", "bob"],
        )
    )
    if mode == "expired_31d":
        session.add(
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=1101,
                number=1101,
                sender=alice,
                user=alice,
                closed_by=alice,
                assignees=[alice, bob],
                received_at=datetime.now(UTC) - timedelta(days=1),
                delivery_id="exp-raw",
            )
        )
        session.commit()
        run_retention(session, now=datetime.now(UTC) + timedelta(days=31))
        session.expire_all()
        assert session.exec(select(RawEvent).where(RawEvent.tenant_id == tenant.id)).all() == []
    elif mode == "missing_id_only":
        untrusted = {"login": "alice"}
        session.add(
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=1101,
                number=1101,
                sender=untrusted,
                user=untrusted,
                closed_by=untrusted,
                assignees=[untrusted, bob],
                delivery_id="no-id-raw",
            )
        )
        session.commit()
    else:
        session.commit()

    recorded_payloads: list[dict[str, object]] = []
    orig_append = AuditService.append

    def spy_append(self: AuditService, sess: Session, **kwargs: object):  # type: ignore[no-untyped-def]
        if kwargs.get("action") == "member.personal_data_purged":
            payload = kwargs.get("request_payload")
            if isinstance(payload, dict):
                recorded_payloads.append(dict(payload))
        return orig_append(self, sess, **kwargs)

    monkeypatch.setattr(AuditService, "append", spy_append)
    with caplog.at_level(logging.WARNING, logger="app.ingestion.retention"):
        assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"

    session.expire_all()
    issue = session.exec(select(Issue).where(Issue.github_id == 1101)).one()
    # Unresolved attribution must NOT be cleared from login, display_name, or HMAC alone.
    assert (issue.author_login, issue.closed_by_login, issue.assignee_logins) == (
        "alice",
        "alice",
        ["alice", "bob"],
    )
    assert len(recorded_payloads) == 1
    if mode in ("expired_31d", "missing_raw", "missing_id_only"):
        assert recorded_payloads[0].get("attribution_evidence") == "unavailable"
        assert "no trusted raw evidence" in caplog.text
    consents = session.exec(
        select(Consent).where(Consent.tenant_id == tenant.id, Consent.member_id == member.id)
    ).all()
    assert all(c.purged_at is not None for c in consents)


@pytest.mark.parametrize("case", ["unrelated_actors_only", "positive_trusted_owner"])
def test_repeat_withdrawal_attribution_evidence_flag(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
    caplog: pytest.LogCaptureFixture,
    case: str,
) -> None:
    """Unrelated actors still flag unavailable attribution; trusted member rows do not."""
    tenant, repo, _member = _seed_cycle2_member(client, session, monkeypatch)
    alice = {"id": 9001, "login": "alice"}
    external_alice = {"id": 9100, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    session.add(
        _make_issue_row(
            tenant,
            repo,
            github_id=1151,
            number=1151,
            author_login="alice",
            closed_by_login="alice",
            assignee_logins=["alice", "bob"],
        )
    )
    if case == "unrelated_actors_only":
        session.add(
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=1151,
                number=1151,
                sender=external_alice,
                user=external_alice,
                closed_by=external_alice,
                assignees=[external_alice, bob],
                delivery_id="unrelated-only-1151",
            )
        )
    else:
        session.add(
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=1151,
                number=1151,
                sender=alice,
                user=alice,
                closed_by=alice,
                assignees=[alice, bob],
                delivery_id="trusted-owner-1151",
            )
        )
    session.commit()

    recorded_payloads: list[dict[str, object]] = []
    orig_append = AuditService.append

    def spy_append(self: AuditService, sess: Session, **kwargs: object):  # type: ignore[no-untyped-def]
        if kwargs.get("action") == "member.personal_data_purged":
            payload = kwargs.get("request_payload")
            if isinstance(payload, dict):
                recorded_payloads.append(dict(payload))
        return orig_append(self, sess, **kwargs)

    monkeypatch.setattr(AuditService, "append", spy_append)
    with caplog.at_level(logging.WARNING, logger="app.ingestion.retention"):
        assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"

    session.expire_all()
    issue = session.exec(select(Issue).where(Issue.github_id == 1151)).one()
    assert len(recorded_payloads) == 1
    if case == "unrelated_actors_only":
        assert (issue.author_login, issue.closed_by_login, issue.assignee_logins) == (
            "alice",
            "alice",
            ["alice", "bob"],
        )
        assert recorded_payloads[0].get("attribution_evidence") == "unavailable"
        assert "no trusted raw evidence" in caplog.text
    else:
        assert (issue.author_login, issue.closed_by_login, issue.assignee_logins) == (
            None,
            None,
            ["bob"],
        )
        assert "attribution_evidence" not in recorded_payloads[0]
        assert "no trusted raw evidence" not in caplog.text


def test_repeat_withdrawal_unlinked_commit_not_cleared(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    tenant, repo, _member = _seed_cycle2_member(client, session, monkeypatch)
    sha = "e" * 40
    session.add(
        Commit(
            tenant_id=tenant.id,
            repo_id=repo.id,
            sha=sha,
            author_login="Alice FreeText",
            committed_at=datetime(2026, 10, 2, tzinfo=UTC),
            message_subject="unlinked commit",
        )
    )
    session.add(
        RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            event_type="backfill.commit",
            payload_json={
                "sha": sha,
                "author": None,
                "commit": {"author": {"date": "2026-10-02T00:00:00Z"}},
            },
            payload_hash="f" * 64,
        )
    )
    session.commit()

    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    session.expire_all()
    assert (
        session.exec(select(Commit).where(Commit.sha == sha)).one().author_login == "Alice FreeText"
    )


def test_repeat_withdrawal_tenant_isolation(
    client: TestClient,
    session: Session,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    tenant_a, _repo_a, _member_a = _seed_cycle2_member(
        client,
        session,
        monkeypatch,
        github_id=9001,
        login="alice",
        slug="tenant-a",
        installation_id=9501,
        repo_github_id=9502,
        full_name="org-a/repo",
    )
    tenant_b = Tenant(slug="tenant-b", name="Tenant B")
    session.add(tenant_b)
    session.commit()
    inst_b = Installation(tenant_id=tenant_b.id, installation_id=9601, account_login="org-b")
    member_b = Member(tenant_id=tenant_b.id, github_id=9001, login="alice")
    session.add_all([inst_b, member_b])
    session.commit()
    repo_b = Repository(
        tenant_id=tenant_b.id,
        installation_id=inst_b.id,
        github_id=9602,
        full_name="org-b/repo",
    )
    session.add(repo_b)
    session.commit()
    session.add(
        Consent(
            tenant_id=tenant_b.id,
            member_id=member_b.id,
            scope_item=SCOPE_INGESTION,
            consent_version=CONSENT_VERSION,
        )
    )
    for t in (tenant_a, tenant_b):
        bob_m = _seed_member(session, t, 9002, "bob")
        session.add(
            Consent(
                tenant_id=t.id,
                member_id=bob_m.id,
                scope_item=SCOPE_INGESTION,
                consent_version=CONSENT_VERSION,
            )
        )
    session.commit()

    alice = {"id": 9001, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    _post_webhook(
        client,
        event="issues",
        delivery_id="iso-tenant-a",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": alice,
            "issue": {
                "id": 1201,
                "number": 1,
                "title": "Tenant A issue",
                "state": "closed",
                "user": alice,
                "closed_by": alice,
                "assignees": [alice, bob],
            },
        },
    )
    _post_webhook(
        client,
        event="issues",
        delivery_id="iso-tenant-b",
        payload={
            "action": "closed",
            "installation": {"id": 9601},
            "repository": {"id": 9602},
            "sender": alice,
            "issue": {
                "id": 1201,
                "number": 1,
                "title": "Tenant B issue",
                "state": "closed",
                "user": alice,
                "closed_by": alice,
                "assignees": [alice, bob],
            },
        },
    )

    assert (
        client.post("/api/v1/tenants/tenant-a/me/consents/a/withdraw").json()["purge"]
        == "completed"
    )
    session.expire_all()
    issue_a = session.exec(
        select(Issue).where(Issue.tenant_id == tenant_a.id, Issue.github_id == 1201)
    ).one()
    issue_b = session.exec(
        select(Issue).where(Issue.tenant_id == tenant_b.id, Issue.github_id == 1201)
    ).one()
    assert (issue_a.author_login, issue_a.closed_by_login, issue_a.assignee_logins) == (
        None,
        None,
        ["bob"],
    )
    assert (issue_b.author_login, issue_b.closed_by_login, issue_b.assignee_logins) == (
        "alice",
        "alice",
        ["alice", "bob"],
    )
    fresh_member_b = session.get(Member, member_b.id)
    assert fresh_member_b is not None and fresh_member_b.active is True
    assert fresh_member_b.login == "alice"
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant_b.id,
                AuditLog.action == "member.personal_data_purged",
            )
        ).all()
        == []
    )


def test_repeat_withdrawal_retries_are_idempotent(
    client: TestClient,
    session: Session,
    engine: Engine,
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    tenant, _repo, member = _seed_cycle2_member(client, session, monkeypatch)
    alice = {"id": 9001, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    _post_webhook(
        client,
        event="issues",
        delivery_id="retry-1301",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": alice,
            "issue": {
                "id": 1301,
                "number": 1301,
                "title": "Retry issue",
                "state": "closed",
                "user": alice,
                "closed_by": alice,
                "assignees": [alice, bob],
            },
        },
    )
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    # Second withdraw call while already withdrawn must not re-purge or emit audit.
    repeat = client.post(f"{_CONSENTS_URL}/a/withdraw").json()
    assert repeat["changed"] is False

    status, _counts = execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=member.id,
        require_withdrawn_ingestion=True,
    )
    assert status == "skipped_already_purged"

    monkeypatch.setattr(worker, "engine", engine)
    session.expire_all()
    consents = session.exec(
        select(Consent).where(Consent.tenant_id == tenant.id, Consent.member_id == member.id)
    ).all()
    for consent in consents:
        asyncio.run(worker.purge_member_job({}, str(tenant.id), str(member.id), str(consent.id)))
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
    # Placeholder login from cycle 2 must never create a second marker.
    assert (
        len(
            session.exec(
                select(WithdrawalLoginMarker).where(
                    WithdrawalLoginMarker.tenant_id == tenant.id,
                    WithdrawalLoginMarker.member_id == member.id,
                )
            ).all()
        )
        == 1
    )


def test_pg_repeat_withdrawal_regrant_race_and_subsequent_purge(
    pg_engine: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real PG16 race: concurrent re-grant blocks cycle-2 purge via row locks."""
    monkeypatch.setattr(
        settings,
        "withdrawal_marker_hmac_secret",
        "synthetic-pg-cycle-marker-key-123456",
    )
    monkeypatch.setattr(settings, "withdrawal_marker_key_id", "k1")

    with Session(pg_engine) as s:
        tenant = Tenant(slug=f"pg-cycle-{uuid_suffix()}", name="PG Cycle")
        s.add(tenant)
        s.commit()
        inst = Installation(
            tenant_id=tenant.id,
            installation_id=100_000 + (int(time.time() * 1000) % 100_000_000),
            account_login="org-pg",
        )
        member = Member(tenant_id=tenant.id, github_id=9001, login="alice")
        s.add_all([inst, member])
        s.commit()
        repo = Repository(
            tenant_id=tenant.id,
            installation_id=inst.id,
            github_id=9902,
            full_name="org-pg/repo",
        )
        s.add(repo)
        s.commit()
        grant_consent(s, tenant.id, member.id, SCOPE_INGESTION)
        s.commit()
        w1, _ = withdraw_consent(s, tenant.id, member.id, SCOPE_INGESTION)
        s.commit()
        assert w1 is not None
        st1, _ = execute_member_purge(
            s,
            tenant_id=tenant.id,
            member_id=member.id,
            expected_withdrawn_consent_id=w1.id,
            require_withdrawn_ingestion=True,
        )
        assert st1 == "purged"

        # Re-grant without sign-in, ingest activity, then create pending w2.
        grant_consent(s, tenant.id, member.id, SCOPE_INGESTION)
        s.commit()
        alice = {"id": 9001, "login": "alice"}
        bob = {"id": 9002, "login": "bob"}
        s.add(
            _make_issue_row(
                tenant,
                repo,
                github_id=2001,
                number=2001,
                author_login="alice",
                closed_by_login="alice",
                assignee_logins=["alice", "bob"],
            )
        )
        s.add(
            _make_raw_issue_event(
                tenant,
                repo,
                issue_id=2001,
                number=2001,
                sender=alice,
                user=alice,
                closed_by=alice,
                assignees=[alice, bob],
                delivery_id="pg-cycle-2001",
            )
        )
        s.commit()
        w2, _ = withdraw_consent(s, tenant.id, member.id, SCOPE_INGESTION)
        s.commit()
        assert w2 is not None
        tenant_id, member_id, w2_id = tenant.id, member.id, w2.id

    locked_ready = threading.Event()
    release_regrant = threading.Event()
    regrant_pid: list[int] = []

    def do_regrant() -> bool:
        with Session(pg_engine) as s_grant:
            pid = int(s_grant.exec(text("SELECT pg_backend_pid()")).one()[0])  # type: ignore[arg-type]
            regrant_pid.append(pid)
            lock_tenants(s_grant, [tenant_id])
            lock_member(s_grant, tenant_id, member_id)
            locked_ready.set()
            assert release_regrant.wait(timeout=5.0)
            _c, created = grant_consent(s_grant, tenant_id, member_id, SCOPE_INGESTION)
            if created:
                AuditService().append(
                    s_grant,
                    tenant_id=tenant_id,
                    actor_id=f"member:{member_id}",
                    action="consent.granted",
                    resource=f"consent:{SCOPE_INGESTION}",
                    request_payload={"scope": SCOPE_INGESTION, "version": CONSENT_VERSION},
                )
            s_grant.commit()
            return created

    def do_purge() -> str:
        with Session(pg_engine) as s_purge:
            status, _counts = execute_member_purge(
                s_purge,
                tenant_id=tenant_id,
                member_id=member_id,
                expected_withdrawn_consent_id=w2_id,
                require_withdrawn_ingestion=True,
            )
            return status

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_grant = pool.submit(do_regrant)
        assert locked_ready.wait(timeout=5.0)
        f_purge = pool.submit(do_purge)
        assert _wait_for_blocker(pg_engine, regrant_pid[0], f_purge)
        release_regrant.set()
        assert f_grant.result(timeout=10.0) is True
        assert f_purge.result(timeout=10.0) == "skipped_regranted"

    with Session(pg_engine) as s_check:
        issue = s_check.exec(
            select(Issue).where(Issue.tenant_id == tenant_id, Issue.github_id == 2001)
        ).one()
        assert (issue.author_login, issue.closed_by_login, issue.assignee_logins) == (
            "alice",
            "alice",
            ["alice", "bob"],
        )
        w2_row = s_check.get(Consent, w2_id)
        assert w2_row is not None and w2_row.purged_at is None

        # Cycle 3 withdrawal without sign-in now purges cleanly.
        w3, changed = withdraw_consent(s_check, tenant_id, member_id, SCOPE_INGESTION)
        s_check.commit()
        assert changed is True and w3 is not None
        st3, _ = execute_member_purge(
            s_check,
            tenant_id=tenant_id,
            member_id=member_id,
            expected_withdrawn_consent_id=w3.id,
            require_withdrawn_ingestion=True,
            allow_multiple_pending=True,
        )
        assert st3 == "purged"
        s_check.expire_all()
        issue_after = s_check.exec(
            select(Issue).where(Issue.tenant_id == tenant_id, Issue.github_id == 2001)
        ).one()
        assert (
            issue_after.author_login,
            issue_after.closed_by_login,
            issue_after.assignee_logins,
        ) == (None, None, ["bob"])
        # Exactly 2 purge audits total (cycle 1 and cycle 3).
        purge_audits = s_check.exec(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.action == "member.personal_data_purged",
            )
        ).all()
        assert len(purge_audits) == 2


@pytest.mark.parametrize("repeat", [True, False])
def test_incomplete_backfill_issue_closer_preserves_prior_owner(
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    repeat: bool,
) -> None:
    """D-F3: backfill.issue closer evidence matches what _upsert_issue actually wrote."""
    if repeat:
        tenant, repo, _ = _seed_cycle2_member(client, session, monkeypatch)
    else:
        tenant, repo = _seed_tenant(session)
        _seed_member(session, tenant, 9001, "alice")
        _login(client, 9001, "owner")

        async def inline(*_args: object) -> bool:
            return False

        monkeypatch.setattr("app.api.consents.enqueue_member_purge", inline)
        monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", inline)
        monkeypatch.setattr(settings, "github_webhook_secret", _WEBHOOK_SECRET)
        assert client.post(_CONSENTS_URL, json={"scope": "a"}).json()["changed"] is True

    bob = {"id": 9002, "login": "bob"}
    closer = {"id": 9001 if repeat else 9100, "login": "alice"}
    for gh_id, login in ((9002, "bob"), *([(9100, "alice-alt")] if not repeat else [])):
        m = _seed_member(session, tenant, gh_id, login)
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=m.id,
                scope_item=SCOPE_INGESTION,
                consent_version=CONSENT_VERSION,
            )
        )
    session.commit()
    # 1801: closed_by=None (preserve prior closer)
    # 1802: closed_by={} (preserve prior closer on backfill.issue)
    # 1803: closed_by={"id": closer_id} (ID-only, no login -> preserve prior closer)
    # 1804: closed_by={"login": ""} (empty login -> preserve prior closer)
    # 1805: closed_by={"login": "bob", "id": 9002} (trusted replacement -> Bob)
    # 1806: closed_by={"login": "alice"} (login-only, no ID -> invalidates prior owner)
    variants: list[dict[str, object] | None] = [
        None,
        {},
        {"id": closer["id"]},
        {"login": ""},
        {"login": "bob", "id": 9002},
        {"login": "alice"},
    ]
    page: list[dict[str, object]] = []
    for gh_id, info in enumerate(variants, 1801):
        issue: dict[str, object] = {
            "id": gh_id,
            "number": gh_id,
            "title": "test",
            "state": "closed",
            "user": bob,
            "assignees": [bob],
        }
        _post_webhook(
            client,
            event="issues",
            delivery_id=f"d-f3-close-{gh_id}",
            payload={
                "action": "closed",
                "installation": {"id": 9501},
                "repository": {"id": 9502},
                "sender": closer,
                "issue": dict(issue, closed_by=closer),
            },
        )
        page.append(dict(issue, closed_by=info))

    class _FakeClient:
        def paginate(self, *_args: object, **_kwargs: object):  # type: ignore[no-untyped-def]
            yield page

    BackfillService(session, _FakeClient(), tenant_id=tenant.id, repo=repo)._ingest_issues(
        datetime.now(UTC)
    )

    # 1807: webhook explicit redaction (closed_by={}) still invalidates prior owner.
    _post_webhook(
        client,
        event="issues",
        delivery_id="d-f3-close-1807",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": closer,
            "issue": {
                "id": 1807,
                "number": 1807,
                "title": "test",
                "state": "closed",
                "user": bob,
                "assignees": [bob],
                "closed_by": closer,
            },
        },
    )
    _post_webhook(
        client,
        event="issues",
        delivery_id="d-f3-redact-1807",
        payload={
            "action": "labeled",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": bob,
            "issue": {
                "id": 1807,
                "number": 1807,
                "title": "test",
                "state": "closed",
                "user": bob,
                "assignees": [bob],
                "closed_by": {},
            },
        },
    )

    def closers() -> list[str | None]:
        session.expire_all()
        return [
            row.closed_by_login
            for row in session.exec(
                select(Issue).where(Issue.repo_id == repo.id).order_by(Issue.github_id)  # type: ignore[arg-type]
            ).all()
        ]

    assert closers() == ["alice", "alice", "alice", "alice", "bob", "alice", None]
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"
    if repeat:
        assert closers() == [None, None, None, None, "bob", "alice", None]
    else:
        assert closers() == ["alice", "alice", "alice", "alice", "bob", None, None]


def test_backfill_issue_explicit_redaction_clears_closer(
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit redaction of a withdrawn closer during backfill clears closed_by_login."""
    tenant, repo, _ = _seed_cycle2_member(client, session, monkeypatch)
    alice = {"id": 9001, "login": "alice"}
    bob = {"id": 9002, "login": "bob"}
    issue = {
        "id": 1810,
        "number": 1810,
        "title": "redacted closer",
        "state": "closed",
        "user": bob,
        "assignees": [bob],
    }
    _post_webhook(
        client,
        event="issues",
        delivery_id="d-f3-redact-bf-close",
        payload={
            "action": "closed",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": alice,
            "issue": dict(issue, closed_by=alice),
        },
    )
    assert client.post(f"{_CONSENTS_URL}/a/withdraw").json()["purge"] == "completed"

    class _FakeClient:
        def paginate(self, *_args: object, **_kwargs: object):  # type: ignore[no-untyped-def]
            yield [dict(issue, closed_by=alice)]

    # Re-ingesting after withdrawal must redact Alice's closer and clear closed_by_login.
    BackfillService(session, _FakeClient(), tenant_id=tenant.id, repo=repo)._ingest_issues(
        datetime.now(UTC)
    )
    session.expire_all()
    row = session.exec(select(Issue).where(Issue.github_id == 1810)).one()
    assert row.closed_by_login is None


def uuid_suffix() -> str:
    return hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:8]
