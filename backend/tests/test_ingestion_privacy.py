"""Regression tests for PR 2 of #177: ingestion-time withdrawal enforcement.

Covers numeric-ID backfill & webhook filtering, RawEvent scrubbing and hash
consistency, Issue.closed_by_login clearing, renamed accounts, reused logins,
commit free-text name handling, co-actor & cross-tenant isolation, inline
fallback vs queued worker replay, failed retry recheck, and explicit re-grant
temporal boundaries under ADR-013.

Correlating a login-only payload (no numeric ``user.id``) to an already-purged
member whose ``Member.login`` was replaced with ``withdrawn-<hash>`` requires
an explicitly approved persistent marker decision and is intentionally NOT
covered by fake numeric IDs here.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import worker
from app.audit.service import AuditService
from app.consents.service import grant_consent, withdraw_consent
from app.core.config import settings
from app.ingestion.backfill import BackfillService
from app.ingestion.privacy import canonical_payload_hash, is_withdrawn_placeholder_login
from app.ingestion.processor import process_raw_event
from app.ingestion.retention import (
    execute_member_purge,
    purge_member_personal_data,
    run_retention,
)
from app.models import (
    Comment,
    Commit,
    Installation,
    Issue,
    Member,
    PullRequest,
    RawEvent,
    Repository,
    Review,
    Tenant,
)


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _seed_workspace(
    session: Session,
    *,
    slug: str = "priv-ws",
    install_id: int = 55001,
    repo_gh_id: int = 66001,
    alice_gh_id: int = 9001,
    bob_gh_id: int = 9002,
    alice_login: str = "alice",
    bob_login: str = "bob",
) -> tuple[Tenant, Installation, Repository, Member, Member]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.flush()
    install = Installation(
        tenant_id=tenant.id,
        installation_id=install_id,
        account_login=f"{slug}-org",
    )
    session.add(install)
    session.flush()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=install.id,
        github_id=repo_gh_id,
        full_name=f"{slug}-org/repo",
        default_branch="main",
        private=False,
    )
    alice = Member(
        tenant_id=tenant.id,
        github_id=alice_gh_id,
        login=alice_login,
        display_name="Alice Example",
        role="owner",
        active=True,
    )
    bob = Member(
        tenant_id=tenant.id,
        github_id=bob_gh_id,
        login=bob_login,
        display_name="Bob Example",
        role="member",
        active=True,
    )
    session.add_all([repo, alice, bob])
    session.commit()
    session.refresh(tenant)
    session.refresh(install)
    session.refresh(repo)
    session.refresh(alice)
    session.refresh(bob)
    return tenant, install, repo, alice, bob


class _NumericIdGitHubClient:
    """Fake GitHub REST client supplying numeric ``id`` fields like real GitHub."""

    def __init__(
        self,
        *,
        alice_id: int = 9001,
        alice_login: str = "alice",
        bob_id: int = 9002,
        bob_login: str = "bob",
        commit_author_name: str = "Alice Example",
    ) -> None:
        self.alice = {"id": alice_id, "login": alice_login}
        self.bob = {"id": bob_id, "login": bob_login}
        self.commit_author_name = commit_author_name

    def paginate(self, path: str, params: dict[str, Any] | None = None) -> list[list[dict[str, Any]]]:
        now_iso = datetime.now(UTC).isoformat()
        if path.endswith("/issues"):
            return [
                [
                    {
                        "id": 1001,
                        "number": 1,
                        "title": "Sample issue",
                        "state": "closed",
                        "user": dict(self.alice),
                        "assignees": [dict(self.alice), dict(self.bob)],
                        "closed_by": dict(self.alice),
                        "labels": [{"name": "bug"}],
                        "created_at": now_iso,
                        "updated_at": now_iso,
                        "closed_at": now_iso,
                    }
                ]
            ]
        if path.endswith("/pulls"):
            return [
                [
                    {
                        "id": 2001,
                        "number": 2,
                        "title": "Sample PR",
                        "state": "open",
                        "user": dict(self.alice),
                        "base": {"ref": "main"},
                        "head": {"sha": "abc123"},
                        "created_at": now_iso,
                        "updated_at": now_iso,
                    }
                ]
            ]
        if path.endswith("/reviews"):
            return [
                [
                    {
                        "id": 3001,
                        "user": dict(self.alice),
                        "state": "APPROVED",
                        "submitted_at": now_iso,
                    },
                    {
                        "id": 3002,
                        "user": dict(self.bob),
                        "state": "COMMENTED",
                        "submitted_at": now_iso,
                    },
                ]
            ]
        if path.endswith("/comments"):
            return [
                [
                    {
                        "id": 4001,
                        "user": dict(self.alice),
                        "body": "should be stripped",
                        "created_at": now_iso,
                        "updated_at": now_iso,
                    },
                    {
                        "id": 4002,
                        "user": dict(self.bob),
                        "body": "bob comment",
                        "created_at": now_iso,
                        "updated_at": now_iso,
                    },
                ]
            ]
        if path.endswith("/commits") and "/pulls/" not in path:
            return [
                [
                    {
                        "sha": "deadbeef1234",
                        "author": dict(self.alice),
                        "committer": dict(self.alice),
                        "commit": {
                            "message": "feat: sample commit",
                            "author": {
                                "name": self.commit_author_name,
                                "email": "alice@example.invalid",
                                "date": now_iso,
                            },
                            "committer": {
                                "name": self.commit_author_name,
                                "email": "alice@example.invalid",
                                "date": now_iso,
                            },
                        },
                    }
                ]
            ]
        return []


def test_purge_clears_closed_by_and_scrubs_raw_events(session: Session) -> None:
    tenant, _install, repo, alice, _bob = _seed_workspace(session)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    BackfillService(
        session, _NumericIdGitHubClient(), tenant_id=tenant.id, repo=repo
    ).run()
    issue = session.exec(select(Issue).where(Issue.repo_id == repo.id)).one()
    assert issue.author_login == "alice"
    assert issue.closed_by_login == "alice"
    assert issue.assignee_logins == ["alice", "bob"]

    purge_member_personal_data(session, tenant_id=tenant.id, member_id=alice.id)
    session.expire_all()

    issue_after = session.exec(select(Issue).where(Issue.repo_id == repo.id)).one()
    assert issue_after.author_login is None
    assert issue_after.closed_by_login is None
    assert issue_after.assignee_logins == ["bob"]

    raw_rows = session.exec(select(RawEvent).where(RawEvent.tenant_id == tenant.id)).all()
    assert raw_rows
    for row in raw_rows:
        blob = json.dumps(row.payload_json)
        assert '"alice"' not in blob
        assert "alice@example.invalid" not in blob
        assert "Alice Example" not in blob
        assert row.payload_hash == canonical_payload_hash(row.payload_json)

    commit = session.exec(select(Commit).where(Commit.repo_id == repo.id)).one()
    assert commit.author_login is None
    assert commit.committed_at is not None
    assert AuditService().verify(session, tenant_id=tenant.id)["valid"] is True


def test_retention_one_year_clears_closed_by_and_assignees(session: Session) -> None:
    tenant, _install, repo, _alice, _bob = _seed_workspace(session)
    old_ts = datetime.now(UTC) - timedelta(days=400)
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=777,
            number=7,
            title="Old issue",
            state="closed",
            author_login="alice",
            assignee_logins=["alice", "bob"],
            closed_by_login="alice",
            created_at=old_ts,
            updated_at=old_ts,
        )
    )
    session.commit()
    run_retention(session)
    session.expire_all()

    issue = session.exec(select(Issue).where(Issue.github_id == 777)).one()
    assert issue.author_login is None
    assert issue.closed_by_login is None
    assert issue.assignee_logins == []


def test_backfill_repeat_preserves_withdrawal_with_numeric_ids(session: Session) -> None:
    tenant, _install, repo, alice, _bob = _seed_workspace(session)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    client = _NumericIdGitHubClient()
    assert BackfillService(session, client, tenant_id=tenant.id, repo=repo).run().status == "ready"

    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    status, _ = execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )
    assert status == "purged"

    # Repeat backfill WITHOUT re-granting consent.
    res = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run()
    assert res.status == "ready"
    session.expire_all()

    member = session.get(Member, alice.id)
    assert member is not None and is_withdrawn_placeholder_login(member.login)

    issue = session.exec(select(Issue).where(Issue.repo_id == repo.id)).one()
    assert issue.author_login is None
    assert issue.closed_by_login is None
    assert issue.assignee_logins == ["bob"]

    pr = session.exec(select(PullRequest).where(PullRequest.repo_id == repo.id)).one()
    assert pr.author_login is None

    reviews = {
        r.github_id: r.reviewer_login
        for r in session.exec(select(Review).where(Review.pr_id == pr.id)).all()
    }
    assert reviews == {3001: None, 3002: "bob"}

    comments = {
        c.github_id: c.author_login
        for c in session.exec(select(Comment).where(Comment.repo_id == repo.id)).all()
    }
    assert comments == {4001: None, 4002: "bob"}

    commit = session.exec(select(Commit).where(Commit.repo_id == repo.id)).one()
    assert commit.author_login is None
    assert commit.committed_at is not None  # aggregate timestamp kept

    for row in session.exec(select(RawEvent).where(RawEvent.tenant_id == tenant.id)).all():
        blob = json.dumps(row.payload_json)
        assert '"alice"' not in blob
        assert "alice@example.invalid" not in blob
        assert "Alice Example" not in blob
        assert row.payload_hash == canonical_payload_hash(row.payload_json)
    assert AuditService().verify(session, tenant_id=tenant.id)["valid"] is True


def test_backfill_renamed_account_suppressed_and_reused_login_preserved(
    session: Session,
) -> None:
    tenant, _install, repo, alice, _bob = _seed_workspace(session)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )

    # Same numeric github_id (9001), renamed login -> MUST remain suppressed.
    BackfillService(
        session,
        _NumericIdGitHubClient(alice_id=9001, alice_login="alice-renamed"),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    session.expire_all()
    issue = session.exec(select(Issue).where(Issue.repo_id == repo.id)).one()
    assert issue.author_login is None
    assert issue.closed_by_login is None
    assert issue.assignee_logins == ["bob"]

    # Different numeric github_id (9999) reusing old login "alice" -> MUST NOT be suppressed.
    BackfillService(
        session,
        _NumericIdGitHubClient(
            alice_id=9999, alice_login="alice", commit_author_name="New Alice"
        ),
        tenant_id=tenant.id,
        repo=repo,
    ).run()
    session.expire_all()
    issue2 = session.exec(select(Issue).where(Issue.repo_id == repo.id)).one()
    assert issue2.author_login == "alice"
    assert issue2.closed_by_login == "alice"
    assert issue2.assignee_logins == ["alice", "bob"]


def test_backfill_pending_withdrawal_suppresses_login_only_and_cross_tenant_isolated(
    session: Session,
) -> None:
    t1, _i1, r1, a1, _b1 = _seed_workspace(
        session, slug="t-one", install_id=55101, repo_gh_id=66101, alice_gh_id=9001
    )
    t2, _i2, r2, a2, _b2 = _seed_workspace(
        session, slug="t-two", install_id=55102, repo_gh_id=66102, alice_gh_id=9001
    )
    grant_consent(session, t1.id, a1.id, "ingestion")
    withdraw_consent(session, t1.id, a1.id, "ingestion")  # un-purged pending
    grant_consent(session, t2.id, a2.id, "ingestion")  # active in tenant 2
    session.commit()

    class _LoginOnlyClient:
        def paginate(self, path: str, params: dict[str, Any] | None = None) -> list[list[dict[str, Any]]]:
            if path.endswith("/issues"):
                return [
                    [
                        {
                            "id": 8801,
                            "number": 1,
                            "title": "Login only issue",
                            "state": "open",
                            "user": {"login": "alice"},
                            "assignees": [{"login": "alice"}, {"login": "bob"}],
                            "created_at": datetime.now(UTC).isoformat(),
                            "updated_at": datetime.now(UTC).isoformat(),
                        }
                    ]
                ]
            return []

    BackfillService(session, _LoginOnlyClient(), tenant_id=t1.id, repo=r1).run()
    BackfillService(session, _LoginOnlyClient(), tenant_id=t2.id, repo=r2).run()
    session.expire_all()

    issue_t1 = session.exec(select(Issue).where(Issue.repo_id == r1.id)).one()
    issue_t2 = session.exec(select(Issue).where(Issue.repo_id == r2.id)).one()
    assert issue_t1.author_login is None
    assert issue_t1.assignee_logins == ["bob"]
    assert issue_t2.author_login == "alice"
    assert issue_t2.assignee_logins == ["alice", "bob"]


def test_webhook_intake_hmac_redacts_raw_event_hashes_retained_and_dedupes(
    client: TestClient, session: Session, monkeypatch: Any
) -> None:
    tenant, install, repo, alice, _bob = _seed_workspace(session)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )

    monkeypatch.setattr(settings, "github_webhook_secret", "whsec-test")

    async def _no_redis(delivery_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _no_redis)

    payload = {
        "action": "closed",
        "installation": {"id": install.installation_id},
        "repository": {"id": repo.github_id, "full_name": repo.full_name},
        "sender": {"id": 9001, "login": "alice"},
        "issue": {
            "id": 1001,
            "number": 1,
            "title": "Closed issue",
            "state": "closed",
            "user": {"id": 9001, "login": "alice"},
            "assignees": [
                {"id": 9001, "login": "alice"},
                {"id": 9002, "login": "bob"},
            ],
            "closed_by": {"id": 9001, "login": "alice"},
            "labels": [{"name": "bug"}],
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
            "closed_at": "2026-12-02T00:00:00Z",
        },
    }
    raw_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = _sign(raw_bytes, "whsec-test")
    delivery_id = f"deliv-{uuid.uuid4()}"

    # Bad signature still rejected on raw bytes.
    bad = client.post(
        "/api/v1/webhooks/github",
        content=raw_bytes,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": "sha256=deadbeef",
        },
    )
    assert bad.status_code == 401

    resp = client.post(
        "/api/v1/webhooks/github",
        content=raw_bytes,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": sig,
        },
    )
    assert resp.status_code == 202
    assert resp.json() == {"status": "accepted"}

    # Duplicate delivery preserved.
    dup = client.post(
        "/api/v1/webhooks/github",
        content=raw_bytes,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery_id,
            "X-Hub-Signature-256": sig,
        },
    )
    assert dup.status_code == 202
    assert dup.json() == {"status": "duplicate"}

    session.expire_all()
    raw_rows = session.exec(select(RawEvent).where(RawEvent.delivery_id == delivery_id)).all()
    assert len(raw_rows) == 1
    assert '"alice"' not in json.dumps(raw_rows[0].payload_json)
    assert raw_rows[0].payload_hash == canonical_payload_hash(raw_rows[0].payload_json)

    issue = session.exec(select(Issue).where(Issue.repo_id == repo.id)).one()
    assert (issue.author_login, issue.closed_by_login, issue.assignee_logins) == (
        None,
        None,
        ["bob"],
    )


def test_queued_event_accepted_before_withdrawal_and_explicit_regrant_cutoff(
    client: TestClient, session: Session, engine: Any, monkeypatch: Any
) -> None:
    tenant, install, repo, alice, _bob = _seed_workspace(session)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    monkeypatch.setattr(settings, "github_webhook_secret", "whsec-q")
    monkeypatch.setattr(worker, "engine", engine)

    queued: list[str] = []

    async def _capture(delivery_id: str) -> bool:
        queued.append(delivery_id)
        return True

    async def _no_rules(*_args: Any, **_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _capture)
    monkeypatch.setattr(worker, "enqueue_tenant_rules", _no_rules)

    def _send(delivery: str, issue_id: int, number: int, action: str = "closed") -> None:
        payload = {
            "action": action,
            "installation": {"id": install.installation_id},
            "repository": {"id": repo.github_id, "full_name": repo.full_name},
            "sender": {"id": 9001, "login": "alice"},
            "issue": {
                "id": issue_id,
                "number": number,
                "title": f"Issue {number}",
                "state": "closed" if action == "closed" else "open",
                "user": {"id": 9001, "login": "alice"},
                "assignees": [
                    {"id": 9001, "login": "alice"},
                    {"id": 9002, "login": "bob"},
                ],
                "closed_by": {"id": 9001, "login": "alice"},
                "created_at": "2026-12-01T00:00:00Z",
                "updated_at": "2026-12-02T00:00:00Z",
            },
        }
        raw_bytes = json.dumps(payload).encode("utf-8")
        r = client.post(
            "/api/v1/webhooks/github",
            content=raw_bytes,
            headers={
                "X-GitHub-Event": "issues",
                "X-GitHub-Delivery": delivery,
                "X-Hub-Signature-256": _sign(raw_bytes, "whsec-q"),
            },
        )
        assert r.status_code == 202

    # Event 1 accepted BEFORE withdrawal (still unprocessed in queue).
    _send("d-before-withdraw", 5001, 1)

    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )

    # Process Event 1 AFTER withdrawal + purge via the real worker coroutine.
    res1 = asyncio.run(worker.process_webhook_event({}, "d-before-withdraw"))
    assert res1 == "issue_upserted"
    session.expire_all()
    i1 = session.exec(select(Issue).where(Issue.github_id == 5001)).one()
    assert (i1.author_login, i1.closed_by_login, i1.assignee_logins) == (
        None,
        None,
        ["bob"],
    )
    ev1 = session.exec(select(RawEvent).where(RawEvent.delivery_id == "d-before-withdraw")).one()
    assert '"alice"' not in json.dumps(ev1.payload_json)
    assert ev1.payload_hash == canonical_payload_hash(ev1.payload_json)

    # Queue Event 2 BEFORE explicit re-grant, then explicitly re-grant ingestion.
    _send("d-pre-regrant", 5002, 2)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    # Backdate ev2 strictly before active grant to make ordering deterministic.
    active_grant = session.exec(
        select(RawEvent).where(RawEvent.delivery_id == "d-pre-regrant")
    ).one()
    active_grant.received_at = datetime.now(UTC) - timedelta(hours=1)
    session.add(active_grant)
    session.commit()

    # Pre-re-grant event processed AFTER re-grant must NOT resurrect pre-re-grant PII.
    res2 = asyncio.run(worker.process_webhook_event({}, "d-pre-regrant"))
    assert res2 == "issue_upserted"
    session.expire_all()
    i2 = session.exec(select(Issue).where(Issue.github_id == 5002)).one()
    assert (i2.author_login, i2.closed_by_login, i2.assignee_logins) == (
        None,
        None,
        ["bob"],
    )

    # New eligible event received AFTER re-grant IS attributed (even while
    # Member.login is still the post-purge placeholder).
    member = session.get(Member, alice.id)
    assert member is not None and is_withdrawn_placeholder_login(member.login)
    _send("d-post-regrant", 5003, 3)
    ev3 = session.exec(select(RawEvent).where(RawEvent.delivery_id == "d-post-regrant")).one()
    ev3.received_at = datetime.now(UTC) + timedelta(seconds=5)
    session.add(ev3)
    session.commit()

    res3 = asyncio.run(worker.process_webhook_event({}, "d-post-regrant"))
    assert res3 == "issue_upserted"
    session.expire_all()
    i3 = session.exec(select(Issue).where(Issue.github_id == 5003)).one()
    assert (i3.author_login, i3.closed_by_login, i3.assignee_logins) == (
        "alice",
        "alice",
        ["alice", "bob"],
    )


def test_push_webhook_unpurged_withdrawal_scrubs_git_author_keeps_date(
    client: TestClient, session: Session, monkeypatch: Any
) -> None:
    tenant, install, repo, alice, _bob = _seed_workspace(session)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    monkeypatch.setattr(settings, "github_webhook_secret", "whsec-push")

    async def _no_redis(delivery_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _no_redis)

    payload = {
        "installation": {"id": install.installation_id},
        "repository": {"id": repo.github_id, "full_name": repo.full_name},
        "pusher": {"name": "alice", "email": "alice@example.invalid"},
        "commits": [
            {
                "id": "c1",
                "author": {
                    "name": "Alice Example",
                    "email": "alice@example.invalid",
                    "username": "alice",
                },
                "timestamp": "2026-12-02T00:00:00Z",
            }
        ],
    }
    raw_bytes = json.dumps(payload).encode("utf-8")
    r = client.post(
        "/api/v1/webhooks/github",
        content=raw_bytes,
        headers={
            "X-GitHub-Event": "push",
            "X-GitHub-Delivery": "deliv-push-1",
            "X-Hub-Signature-256": _sign(raw_bytes, "whsec-push"),
        },
    )
    assert r.status_code == 202
    session.expire_all()
    ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == "deliv-push-1")).one()
    blob = json.dumps(ev.payload_json)
    assert "alice" not in blob.lower()
    assert "alice@example.invalid" not in blob
    assert ev.payload_hash == canonical_payload_hash(ev.payload_json)
    assert ev.processed_at is not None


def test_failed_event_retry_rechecks_withdrawal_before_writing(
    session: Session,
) -> None:
    tenant, _install, repo, alice, _bob = _seed_workspace(session)
    grant_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    # Unprocessed event sitting in DB (simulating a previous transient error).
    ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="deliv-retry-1",
        event_type="issues",
        payload_json={
            "action": "opened",
            "sender": {"id": 9001, "login": "alice"},
            "issue": {
                "id": 6001,
                "number": 10,
                "title": "Retry issue",
                "state": "open",
                "user": {"id": 9001, "login": "alice"},
                "assignees": [{"id": 9001, "login": "alice"}],
                "created_at": "2026-12-01T00:00:00Z",
                "updated_at": "2026-12-01T00:00:00Z",
            },
        },
        payload_hash="placeholder",
    )
    session.add(ev)
    session.commit()

    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )

    result = process_raw_event(session, ev)
    session.commit()
    assert result == "issue_upserted"
    session.expire_all()
    issue = session.exec(select(Issue).where(Issue.github_id == 6001)).one()
    assert issue.author_login is None
    assert issue.assignee_logins == []
