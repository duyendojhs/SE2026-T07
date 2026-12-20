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


def test_f02_case_insensitive_purge_immediately_after_purge(session: Session) -> None:
    """F02: Member.login='alice' must purge 'Alice'/'ALICE' across all fields immediately."""
    t1, _i1, r1, alice, _bob = _seed_workspace(
        session, slug="f02-t1", install_id=56001, repo_gh_id=66011
    )
    t2, _i2, r2, _a2, _b2 = _seed_workspace(
        session, slug="f02-t2", install_id=56002, repo_gh_id=66012, alice_login="Alice"
    )
    grant_consent(session, t1.id, alice.id, "ingestion")
    session.commit()

    now = datetime.now(UTC)
    pr1 = PullRequest(
        tenant_id=t1.id,
        repo_id=r1.id,
        github_id=7101,
        number=1,
        title="Case PR",
        state="open",
        author_login="Alice",
        created_at=now,
        updated_at=now,
    )
    session.add(pr1)
    session.flush()
    session.add_all(
        [
            Issue(
                tenant_id=t1.id,
                repo_id=r1.id,
                github_id=7001,
                number=1,
                title="Case issue",
                state="closed",
                author_login="Alice",
                closed_by_login="ALICE",
                assignee_logins=["Alice", "bob"],
                created_at=now,
                updated_at=now,
            ),
            Review(
                tenant_id=t1.id,
                pr_id=pr1.id,
                github_id=7201,
                reviewer_login="aLiCe",
                state="APPROVED",
                submitted_at=now,
            ),
            Comment(
                tenant_id=t1.id,
                repo_id=r1.id,
                github_id=7301,
                parent_type="issue",
                parent_id=1,
                author_login="ALICE",
                created_at=now,
                updated_at=now,
            ),
            Commit(
                tenant_id=t1.id,
                repo_id=r1.id,
                sha="case-sha-1",
                author_login="Alice",
                committed_at=now,
                message_subject="login case",
            ),
            Commit(
                tenant_id=t1.id,
                repo_id=r1.id,
                sha="case-sha-2",
                author_login="alice example",  # matches display_name case-insensitively
                committed_at=now,
                message_subject="display name case",
            ),
            # Unrelated tenant row must stay untouched.
            Issue(
                tenant_id=t2.id,
                repo_id=r2.id,
                github_id=7999,
                number=1,
                title="Other tenant",
                state="open",
                author_login="Alice",
                closed_by_login="Alice",
                assignee_logins=["Alice"],
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    session.commit()

    withdraw_consent(session, t1.id, alice.id, "ingestion")
    session.commit()
    status, counts = execute_member_purge(
        session, tenant_id=t1.id, member_id=alice.id, require_withdrawn_ingestion=True
    )
    assert status == "purged"
    # Issue counts once despite matching author_login, closed_by_login, and assignee_logins.
    assert counts["logins_anonymized"] == 6
    session.expire_all()

    iss1 = session.exec(select(Issue).where(Issue.github_id == 7001)).one()
    assert (iss1.author_login, iss1.closed_by_login, iss1.assignee_logins) == (
        None,
        None,
        ["bob"],
    )
    assert session.exec(select(PullRequest).where(PullRequest.github_id == 7101)).one().author_login is None
    assert session.exec(select(Review).where(Review.github_id == 7201)).one().reviewer_login is None
    assert session.exec(select(Comment).where(Comment.github_id == 7301)).one().author_login is None
    assert session.exec(select(Commit).where(Commit.sha == "case-sha-1")).one().author_login is None
    assert session.exec(select(Commit).where(Commit.sha == "case-sha-2")).one().author_login is None

    # Tenant 2 untouched.
    iss2 = session.exec(select(Issue).where(Issue.github_id == 7999)).one()
    assert (iss2.author_login, iss2.closed_by_login, iss2.assignee_logins) == (
        "Alice",
        "Alice",
        ["Alice"],
    )


def test_f02_repeat_purge_placeholder_login_does_not_scrub_literal_withdrawn(
    session: Session,
) -> None:
    tenant, _install, repo, alice, _bob = _seed_workspace(
        session, slug="f02-ph", install_id=56003, repo_gh_id=66013
    )
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )
    session.refresh(alice)
    assert is_withdrawn_placeholder_login(alice.login)
    placeholder = alice.login

    # Seed an unrelated row carrying the placeholder literal, then re-grant + re-withdraw + re-purge.
    now = datetime.now(UTC)
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=7401,
            number=99,
            title="Literal placeholder",
            state="open",
            author_login=placeholder,
            created_at=now,
            updated_at=now,
        )
    )
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )
    session.expire_all()
    assert session.exec(select(Issue).where(Issue.github_id == 7401)).one().author_login == placeholder


def test_f01_original_fake_github_client_login_only_backfill_after_purge(
    session: Session, engine: Any
) -> None:
    """F01: Original FakeGitHubClient (no numeric IDs) stays cleared after purge."""
    from test_backfill import FakeGitHubClient  # keep original fixture untouched!

    tenant, _install, repo, alice, _bob = _seed_workspace(
        session, slug="f01-orig", install_id=56011, repo_gh_id=66021
    )
    t_other, _i2, r_other, _a2, _b2 = _seed_workspace(
        session, slug="f01-other", install_id=56012, repo_gh_id=66022
    )
    grant_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    BackfillService(session, FakeGitHubClient(), tenant_id=tenant.id, repo=repo).run()
    assert session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.github_id == 1001)).one().author_login == "alice"

    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    assert execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )[0] == "purged"

    # Repeat backfill with original login-only FakeGitHubClient (no re-grant).
    assert BackfillService(session, FakeGitHubClient(), tenant_id=tenant.id, repo=repo).run().status == "ready"
    # Unrelated tenant with NO purged member retains normal login-only behavior.
    assert BackfillService(session, FakeGitHubClient(), tenant_id=t_other.id, repo=r_other).run().status == "ready"

    # Verify in a completely fresh DB session.
    with Session(engine) as fresh:
        iss = fresh.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.github_id == 1001)).one()
        assert iss.author_login is None
        # Active tenant-scoped HMAC marker suppresses withdrawn Alice only,
        # preserving unrelated login-only Bob.
        assert iss.assignee_logins == ["bob"]
        assert iss.title is not None and iss.created_at is not None  # aggregates kept
        cm = fresh.exec(select(Commit).where(Commit.repo_id == repo.id)).all()
        assert cm and all(c.author_login is None for c in cm)
        for ev in fresh.exec(select(RawEvent).where(RawEvent.tenant_id == tenant.id)).all():
            assert '"alice"' not in json.dumps(ev.payload_json).lower()
            assert ev.payload_hash == canonical_payload_hash(ev.payload_json)

        other_iss = fresh.exec(select(Issue).where(Issue.repo_id == r_other.id, Issue.github_id == 1001)).one()
        assert other_iss.author_login == "alice"


def test_f01_mixed_numeric_bob_preserved_and_malformed_ids_suppressed(
    client: TestClient, session: Session, engine: Any, monkeypatch: Any
) -> None:
    """With active HMAC marker, numeric-ID bob and unrelated login-only carol survive while malformed/withdrawn alice IDs are suppressed."""
    tenant, install, repo, alice, _bob = _seed_workspace(
        session, slug="f01-mix", install_id=56021, repo_gh_id=66031
    )
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )

    monkeypatch.setattr(settings, "github_webhook_secret", "whsec-f01")

    async def _no_redis(_d: str) -> bool:
        return False

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _no_redis)

    # Mixed issue payload: eligible numeric-ID bob + unrelated login-only carol + malformed alice IDs
    issue_payload = {
        "action": "closed",
        "installation": {"id": install.installation_id},
        "repository": {"id": repo.github_id, "full_name": repo.full_name},
        "sender": {"id": "9001", "login": "alice"},  # stringified ID -> untrusted
        "issue": {
            "id": 8801,
            "number": 1,
            "title": "Mixed",
            "state": "closed",
            "user": {"id": 0, "login": "alice"},  # zero ID -> untrusted
            "assignees": [
                {"id": 9002, "login": "bob"},  # trusted numeric ID -> preserved
                {"id": -1, "login": "alice"},  # negative ID -> suppressed
                {"id": True, "login": "alice"},  # bool ID -> suppressed
                {"id": None, "login": "alice"},  # null ID -> suppressed
                {"login": "carol"},  # unrelated login-only -> preserved with active marker
            ],
            "closed_by": {"id": "bad", "login": "alice"},
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
        },
    }
    raw1 = json.dumps(issue_payload).encode("utf-8")
    r1 = client.post(
        "/api/v1/webhooks/github",
        content=raw1,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "f01-mix-1",
            "X-Hub-Signature-256": _sign(raw1, "whsec-f01"),
        },
    )
    assert r1.status_code == 202

    with Session(engine) as fresh:
        iss = fresh.exec(select(Issue).where(Issue.github_id == 8801)).one()
        assert iss.author_login is None
        assert iss.closed_by_login is None
        assert iss.assignee_logins == ["bob", "carol"]

        ev_issue = fresh.exec(select(RawEvent).where(RawEvent.delivery_id == "f01-mix-1")).one()
        assert "alice" not in json.dumps(ev_issue.payload_json).lower()
        assert "carol" in json.dumps(ev_issue.payload_json).lower()
        assert ev_issue.payload_hash == canonical_payload_hash(ev_issue.payload_json)


def test_f01_push_webhook_after_purge_minimizes_git_identity_and_redacts_alice(
    client: TestClient, session: Session, engine: Any, monkeypatch: Any
) -> None:
    """Standalone push RawEvent test (split from mixed issue test so earlier failures cannot mask it)."""
    tenant, install, repo, alice, _bob = _seed_workspace(
        session, slug="f01-push", install_id=56025, repo_gh_id=66035
    )
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )

    monkeypatch.setattr(settings, "github_webhook_secret", "whsec-f01")

    async def _no_redis(_d: str) -> bool:
        return False

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _no_redis)

    push_payload = {
        "installation": {"id": install.installation_id},
        "repository": {"id": repo.github_id, "full_name": repo.full_name},
        "pusher": {"name": "Alice Example", "email": "alice@example.invalid"},
        "commits": [
            {
                "id": "push-sha-1",
                "author": {
                    "name": "Alice Example",
                    "username": "alice",
                    "email": "alice@example.invalid",
                },
                "committer": {
                    "name": "Alice Example",
                    "username": "alice",
                    "email": "alice@example.invalid",
                },
                "timestamp": "2026-12-02T00:00:00Z",
            },
            {
                "id": "push-sha-2",
                "author": {
                    "name": "Alice Example",
                    "email": "alice@example.invalid",
                },
                "committer": {
                    "name": "Bob Example",
                    "username": "bob",
                    "email": "bob@example.invalid",
                },
                "timestamp": "2026-12-02T00:05:00Z",
            },
        ],
        "head_commit": {
            "id": "push-sha-2",
            "author": {
                "name": "Alice Example",
                "email": "alice@example.invalid",
            },
            "committer": {
                "name": "Bob Example",
                "username": "bob",
                "email": "bob@example.invalid",
            },
            "timestamp": "2026-12-02T00:05:00Z",
        },
    }
    raw2 = json.dumps(push_payload).encode("utf-8")
    r2 = client.post(
        "/api/v1/webhooks/github",
        content=raw2,
        headers={
            "X-GitHub-Event": "push",
            "X-GitHub-Delivery": "f01-mix-push",
            "X-Hub-Signature-256": _sign(raw2, "whsec-f01"),
        },
    )
    assert r2.status_code == 202

    with Session(engine) as fresh:
        ev_push = fresh.exec(select(RawEvent).where(RawEvent.delivery_id == "f01-mix-push")).one()
        pj = ev_push.payload_json
        push_blob = json.dumps(pj).lower()
        assert "alice" not in push_blob
        assert "alice@example.invalid" not in push_blob
        assert "bob@example.invalid" not in push_blob
        assert "bob example" not in push_blob
        assert pj["pusher"] is None
        assert pj["commits"][0]["author"] is None
        assert pj["commits"][0]["committer"] is None
        assert pj["commits"][0]["timestamp"] == "2026-12-02T00:00:00Z"
        assert pj["commits"][1]["author"] is None
        assert pj["commits"][1]["committer"] == {"username": "bob"}
        assert pj["head_commit"]["author"] is None
        assert pj["head_commit"]["committer"] == {"username": "bob"}
        assert pj["repository"]["full_name"] == repo.full_name
        assert ev_push.payload_hash == canonical_payload_hash(pj)


def test_f01_regrant_suppresses_pre_regrant_login_only_queued_event(
    session: Session, engine: Any
) -> None:
    """Purged member re-granted at T: older login-only queued event (< T) stays suppressed."""
    tenant, _install, repo, alice, _bob = _seed_workspace(
        session, slug="f01-reg", install_id=56031, repo_gh_id=66041
    )
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    execute_member_purge(
        session, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
    )

    old_ts = datetime.now(UTC) - timedelta(hours=2)
    session.add(
        RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            delivery_id="f01-old-lo",
            event_type="issues",
            payload_json={
                "action": "opened",
                "issue": {
                    "id": 9801,
                    "number": 1,
                    "title": "Old login-only",
                    "state": "open",
                    "user": {"login": "alice"},
                    "created_at": "2026-12-01T00:00:00Z",
                    "updated_at": "2026-12-01T00:00:00Z",
                },
            },
            payload_hash="init",
            received_at=old_ts,
        )
    )
    session.commit()

    # Explicit re-grant occurs AFTER old_ts.
    grant_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == "f01-old-lo")).one()
    assert process_raw_event(session, ev, skip_if_processed=True) == "issue_upserted"
    session.commit()

    with Session(engine) as fresh:
        iss = fresh.exec(select(Issue).where(Issue.github_id == 9801)).one()
        assert iss.author_login is None
        ev_after = fresh.exec(select(RawEvent).where(RawEvent.delivery_id == "f01-old-lo")).one()
        assert "alice" not in json.dumps(ev_after.payload_json).lower()
        assert ev_after.payload_hash == canonical_payload_hash(ev_after.payload_json)


def test_f01_commit_absent_platform_author_never_uses_free_text_name(
    session: Session,
) -> None:
    from app.ingestion.normalizer import normalize_commit

    tenant, _install, repo, _alice, _bob = _seed_workspace(
        session, slug="f01-ft", install_id=56041, repo_gh_id=66051
    )
    row = normalize_commit(
        {
            "sha": "ft-sha-1",
            "author": None,
            "commit": {
                "message": "feat: x",
                "author": {"name": "alice", "date": datetime.now(UTC).isoformat()},
            },
        },
        tenant_id=tenant.id,
        repo_id=repo.id,
    )
    assert row["author_login"] is None
    assert row["committed_at"] is not None


def test_f06_singular_actors_and_installation_account_intake_purge_replay(
    client: TestClient, session: Session, engine: Any, monkeypatch: Any
) -> None:
    """F06: Redact requested_reviewer, member, dismissed_by, suspended_by, and personal installation.account."""
    from app.ingestion.privacy import load_withdrawal_filter, redact_payload_for_withdrawal

    t1, install1, repo1, alice, _bob = _seed_workspace(
        session, slug="f06-t1", install_id=57001, repo_gh_id=67001
    )
    t2, install2, repo2, a2, _b2 = _seed_workspace(
        session, slug="f06-t2", install_id=57002, repo_gh_id=67002
    )
    grant_consent(session, t1.id, alice.id, "ingestion")
    grant_consent(session, t2.id, a2.id, "ingestion")
    session.commit()

    monkeypatch.setattr(settings, "github_webhook_secret", "whsec-f06")
    monkeypatch.setattr(worker, "engine", engine)
    queued: list[str] = []

    async def _capture(delivery_id: str) -> bool:
        queued.append(delivery_id)
        return True

    async def _no_rules(*_args: Any, **_kwargs: Any) -> bool:
        return True

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _capture)
    monkeypatch.setattr(worker, "enqueue_tenant_rules", _no_rules)

    def _post(event: str, delivery: str, body_dict: dict[str, Any], sig_override: str | None = None) -> Any:
        raw = json.dumps(body_dict).encode("utf-8")
        return client.post(
            "/api/v1/webhooks/github",
            content=raw,
            headers={
                "X-GitHub-Event": event,
                "X-GitHub-Delivery": delivery,
                "X-Hub-Signature-256": sig_override or _sign(raw, "whsec-f06"),
            },
        )

    alice_obj = {"id": 9001, "login": "alice", "avatar_url": "https://avatars.invalid/alice"}
    bob_obj = {"id": 9002, "login": "bob", "avatar_url": "https://avatars.invalid/bob"}
    reused_obj = {"id": 9999, "login": "alice"}

    # Pre-withdrawal queued event (must be scrubbed on replay after purge).
    pre_rr = {
        "action": "review_requested",
        "installation": {"id": install1.installation_id, "account": {"id": 9001, "login": "alice", "type": "User"}},
        "repository": {"id": repo1.github_id, "full_name": "alice/alice-app", "name": "alice-app"},
        "organization": {"id": 50001, "login": "alice"},
        "enterprise": {"id": 60001, "slug": "alice"},
        "requested_reviewer": alice_obj,
        "requested_team": {"id": 70001, "slug": "alice-team", "name": "Alice Team"},
        "billing": {"account": {"id": 9001, "login": "alice", "type": "Organization"}},
        "sender": bob_obj,
        "pull_request": {
            "id": 9101,
            "number": 8,
            "title": "PR F06",
            "state": "open",
            "user": bob_obj,
            "base": {"ref": "main"},
            "head": {"ref": "alice/feat", "sha": "sha1"},
            "requested_reviewers": [alice_obj, bob_obj],
            "labels": [{"name": "backend"}],
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
        },
    }
    assert _post("pull_request", "f06-pre-queued", pre_rr).status_code == 202

    # Pre-withdrawal existing RawEvent for member, dismissed_by, and suspended_by (must be scrubbed on purge).
    pre_member = {
        "action": "added",
        "installation": {"id": install1.installation_id, "suspended_by": alice_obj},
        "repository": {"id": repo1.github_id, "full_name": "alice/alice-app"},
        "member": alice_obj,
        "review": {"id": 8201, "state": "DISMISSED", "user": bob_obj, "dismissed_by": alice_obj},
        "sender": bob_obj,
    }
    assert _post("member", "f06-pre-member", pre_member).status_code == 202

    # Withdraw and purge Alice in tenant 1 (tenant 2 remains active).
    withdraw_consent(session, t1.id, alice.id, "ingestion")
    session.commit()
    assert execute_member_purge(
        session, tenant_id=t1.id, member_id=alice.id, require_withdrawn_ingestion=True
    )[0] == "purged"

    # Bad signature rejected.
    assert _post("pull_request", "f06-bad-sig", pre_rr, sig_override="sha256=bad").status_code == 401

    # Intake after purge: singular requested_reviewer redacted; duplicate delivery returns duplicate.
    assert _post("pull_request", "f06-post-rr", pre_rr).status_code == 202
    dup = _post("pull_request", "f06-post-rr", pre_rr)
    assert dup.status_code == 202 and dup.json() == {"status": "duplicate"}

    # Organization installation.account (even sharing login "alice") preserved.
    org_payload = {
        "action": "created",
        "installation": {"id": install1.installation_id, "account": {"id": 88001, "login": "alice", "type": "Organization"}},
        "repository": {"id": repo1.github_id, "full_name": "alice/alice-app"},
        "requested_reviewer": reused_obj,  # different positive numeric ID -> preserved!
        "sender": bob_obj,
    }
    assert _post("installation", "f06-org-reused", org_payload).status_code == 202

    # Cross-tenant (tenant 2 active): all positions retained verbatim.
    t2_payload = {
        "action": "review_requested",
        "installation": {"id": install2.installation_id, "account": {"id": 9001, "login": "alice", "type": "User"}},
        "repository": {"id": repo2.github_id, "full_name": repo2.full_name},
        "requested_reviewer": alice_obj,
        "member": alice_obj,
        "sender": bob_obj,
        "pull_request": {
            "id": 9201,
            "number": 1,
            "title": "T2 PR",
            "state": "open",
            "user": bob_obj,
            "requested_reviewers": [alice_obj, bob_obj],
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
        },
    }
    assert _post("pull_request", "f06-t2", t2_payload).status_code == 202

    # Replay pre-withdrawal queued event via real worker coroutine.
    assert asyncio.run(worker.process_webhook_event({}, "f06-pre-queued")) == "pull_request_upserted"

    with Session(engine) as fresh:
        for deliv in ("f06-pre-queued", "f06-post-rr"):
            ev = fresh.exec(select(RawEvent).where(RawEvent.delivery_id == deliv)).one()
            pj = ev.payload_json
            assert pj["requested_reviewer"] is None
            assert pj["installation"]["account"] is None
            assert pj["pull_request"]["requested_reviewers"] == [bob_obj]
            # Non-personal & non-installation metadata preserved even when containing "alice".
            assert pj["repository"]["full_name"] == "alice/alice-app"
            assert pj["pull_request"]["head"]["ref"] == "alice/feat"
            assert pj["requested_team"] == {"id": 70001, "slug": "alice-team", "name": "Alice Team"}
            assert pj["organization"] == {"id": 50001, "login": "alice"}
            assert pj["enterprise"] == {"id": 60001, "slug": "alice"}
            assert pj["billing"]["account"] == {"id": 9001, "login": "alice", "type": "Organization"}
            assert ev.payload_hash == canonical_payload_hash(pj)

        ev_mem = fresh.exec(select(RawEvent).where(RawEvent.delivery_id == "f06-pre-member")).one()
        assert ev_mem.payload_json["member"] is None
        assert ev_mem.payload_json["review"]["dismissed_by"] is None
        assert ev_mem.payload_json["review"]["user"] == bob_obj
        assert ev_mem.payload_json["installation"]["suspended_by"] is None
        assert ev_mem.payload_hash == canonical_payload_hash(ev_mem.payload_json)

        ev_org = fresh.exec(select(RawEvent).where(RawEvent.delivery_id == "f06-org-reused")).one()
        assert ev_org.payload_json["installation"]["account"] == {"id": 88001, "login": "alice", "type": "Organization"}
        assert ev_org.payload_json["requested_reviewer"] == reused_obj
        assert ev_org.payload_hash == canonical_payload_hash(ev_org.payload_json)

        ev_t2 = fresh.exec(select(RawEvent).where(RawEvent.delivery_id == "f06-t2")).one()
        assert ev_t2.payload_json["requested_reviewer"] == alice_obj
        assert ev_t2.payload_json["member"] == alice_obj
        assert ev_t2.payload_json["installation"]["account"]["login"] == "alice"

        # Unknown / missing / malformed account types & non-dict values never crash and fail closed.
        wf = load_withdrawal_filter(fresh, t1.id)
        for bad_acct in (
            {"id": 9001, "login": "alice"},  # missing type
            {"id": 9001, "login": "alice", "type": "Enterprise"},  # unknown type
            {"id": 9001, "login": "alice", "type": 123},  # non-string type
            {"id": 9001, "login": "alice", "type": None},  # null type
            {"login": "alice", "type": ["Organization"]},  # malformed list type for withdrawn alice
        ):
            out, changed = redact_payload_for_withdrawal({"installation": {"id": 1, "account": bad_acct}}, wf)
            assert changed is True and out["installation"]["account"] is None

        # Unrelated login-only carol stays preserved while active HMAC marker verifies.
        carol_out, carol_changed = redact_payload_for_withdrawal(
            {"installation": {"id": 1, "account": {"login": "carol", "type": ["Organization"]}}},
            wf,
        )
        assert carol_changed is False and carol_out["installation"]["account"]["login"] == "carol"

        for non_dict_acct in (None, 123, ["alice"], "alice"):
            out, _ = redact_payload_for_withdrawal({"installation": {"id": 1, "account": non_dict_acct}}, wf)
            assert out["installation"]["account"] == non_dict_acct

        # Idempotency check on already-redacted {"date": ...} actor dict.
        red_date, ch_date = redact_payload_for_withdrawal(
            {"commit": {"author": {"date": "2026-12-01T00:00:00Z"}}, "author": {"date": "2026-12-01T00:00:00Z"}},
            wf,
        )
        assert ch_date is False and red_date["author"] == {"date": "2026-12-01T00:00:00Z"}

        # Explicit re-grant: pre-re-grant requested_reviewer stays suppressed; post-re-grant attributed.
        grant_consent(fresh, t1.id, alice.id, "ingestion")
        fresh.commit()
        wf_rg = load_withdrawal_filter(fresh, t1.id)
        old_ev, old_ch = redact_payload_for_withdrawal(
            {"installation": {"id": 1}, "requested_reviewer": alice_obj},
            wf_rg,
            event_received_at=datetime.now(UTC) - timedelta(hours=1),
        )
        new_ev, new_ch = redact_payload_for_withdrawal(
            {"installation": {"id": 1}, "requested_reviewer": alice_obj},
            wf_rg,
            event_received_at=datetime.now(UTC) + timedelta(seconds=5),
        )
        assert old_ch is True and old_ev["requested_reviewer"] is None
        assert new_ch is False and new_ev["requested_reviewer"] == alice_obj


def test_f05_stale_identity_map_refresh_and_lock_helper(session: Session, engine: Any) -> None:
    """F05: execute_member_purge refreshes preloaded rows and active_consent avoids stale cache."""
    from app.consents.service import active_consent, lock_tenant_members

    tenant, _install, repo, alice, _bob = _seed_workspace(
        session, slug="f05-stale", install_id=57101, repo_gh_id=67101
    )
    with Session(engine) as s1:
        _c, _ = grant_consent(s1, tenant.id, alice.id, "ingestion")
        s1.commit()
        # Preload Consent into s1's identity map.
        assert active_consent(s1, alice.id, "ingestion", tenant_id=tenant.id) is not None
        now = datetime.now(UTC)
        iss = Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=7501,
            number=1,
            title="Stale",
            state="open",
            author_login=None,
            assignee_logins=[],
            created_at=now,
            updated_at=now,
        )
        s1.add(iss)
        s1.commit()
        # Cache iss with author_login=None in s1.
        _ = iss.author_login

        # External session withdraws consent and adds Alice onto the issue.
        with Session(engine) as s2:
            withdraw_consent(s2, tenant.id, alice.id, "ingestion")
            iss2 = s2.exec(select(Issue).where(Issue.github_id == 7501)).one()
            iss2.author_login = "alice"
            iss2.assignee_logins = ["alice"]
            s2.add(iss2)
            s2.commit()

        # s1 MUST observe the fresh withdrawn consent and fresh Issue PII.
        assert active_consent(s1, alice.id, "ingestion", tenant_id=tenant.id) is None
        locked = lock_tenant_members(s1, tenant.id)
        assert [m.id for m in locked] == sorted(m.id for m in locked)
        st, _ = execute_member_purge(
            s1, tenant_id=tenant.id, member_id=alice.id, require_withdrawn_ingestion=True
        )
        assert st == "purged"

    with Session(engine) as fresh:
        iss_f = fresh.exec(select(Issue).where(Issue.github_id == 7501)).one()
        assert iss_f.author_login is None and iss_f.assignee_logins == []
