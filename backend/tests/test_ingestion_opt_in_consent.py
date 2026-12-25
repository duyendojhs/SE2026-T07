"""Opt-in ingestion consent enforcement tests (ADR-013 Option A, #271)."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth.session import SessionData, create_session_token
from app.consents.service import grant_consent, withdraw_consent
from app.contributions.service import build_contribution_map, count_by_login
from app.core.config import settings
from app.graph.service import build_graph
from app.ingestion.backfill import BackfillService
from app.ingestion.privacy import withdrawn_github_ids
from app.ingestion.processor import process_raw_event
from app.metrics.service import (
    PrFact,
    ReviewFact,
    prs_awaiting_review,
    review_concentration_hhi,
    review_latency_hours,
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
from app.readiness.service import PrFileFact, PrReviewFact, build_readiness_matrix

_WEBHOOK_SECRET = "synthetic-opt-in-consent-webhook-secret"


def _sign(raw: bytes) -> str:
    return "sha256=" + hmac.new(_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()


class _FullBackfillFakeClient:
    def __init__(
        self,
        *,
        issues: list[dict[str, Any]],
        prs: list[dict[str, Any]],
        reviews: dict[int, list[dict[str, Any]]],
        comments: dict[int, list[dict[str, Any]]],
        commits: list[dict[str, Any]],
    ) -> None:
        self._issues = issues
        self._prs = prs
        self._reviews = reviews
        self._comments = comments
        self._commits = commits

    def pull_request_size(self, full_name: str, number: int) -> dict[str, int] | None:
        return {"additions": 10, "deletions": 2, "changedFiles": 1}

    def pull_request_files(self, full_name: str, number: int) -> list[dict[str, Any]]:
        return [{"path": "backend/app/sample.py", "additions": 10, "deletions": 2}]

    def paginate(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        if path.endswith("/issues"):
            yield self._issues
            return
        if path.endswith("/pulls"):
            yield self._prs
            return
        if path.endswith("/reviews"):
            num = int(path.split("/")[-2])
            if num in self._reviews:
                yield self._reviews[num]
            return
        if path.endswith("/comments"):
            num = int(path.split("/")[-2])
            if num in self._comments:
                yield self._comments[num]
            return
        if "/pulls/" in path and path.endswith("/commits"):
            yield self._commits
            return
        if path.endswith("/commits"):
            yield self._commits


def _seed_workspace(
    session: Session, *, slug: str, install_id: int, repo_gh_id: int
) -> tuple[Tenant, Repository, Member, Member, Member]:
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
    consented = Member(
        tenant_id=tenant.id, github_id=9001, login="consented-user", role="owner", active=True
    )
    never_granted = Member(
        tenant_id=tenant.id, github_id=9002, login="never-granted", role="member", active=True
    )
    withdrawn = Member(
        tenant_id=tenant.id, github_id=9003, login="withdrawn-user", role="member", active=True
    )
    session.add_all([repo, consented, never_granted, withdrawn])
    session.flush()
    grant_consent(session, tenant.id, consented.id, "ingestion")
    grant_consent(session, tenant.id, withdrawn.id, "ingestion")
    withdraw_consent(session, tenant.id, withdrawn.id, "ingestion")
    session.commit()
    return tenant, repo, consented, never_granted, withdrawn


def test_backfill_enforces_active_ingestion_consent_across_all_states_and_regrant(
    session: Session,
) -> None:
    tenant, repo, _consented, never_granted, withdrawn = _seed_workspace(
        session, slug="optin-bf", install_id=9401, repo_gh_id=9402
    )
    assert withdrawn_github_ids(session, tenant.id, {9001, 9002, 9003, 9999}) == {
        9002,
        9003,
        9999,
    }

    # Actors: active, never-granted (ID & login-only), withdrawn, external non-member, bot.
    a_active = {"id": 9001, "login": "consented-user"}
    a_none = {"id": 9002, "login": "never-granted"}
    a_none_login_only = {"login": "never-granted"}
    a_withdrawn = {"id": 9003, "login": "withdrawn-user"}
    a_external = {"id": 9999, "login": "external-actor"}
    a_external_login_only = {"login": "external-login-only"}
    a_bot = {"id": 49699333, "login": "dependabot[bot]", "type": "Bot"}

    issues = [
        {
            "id": 101,
            "number": 1,
            "title": "Consented issue",
            "state": "closed",
            "user": a_active,
            "closed_by": a_active,
            "assignees": [a_active, a_none, a_withdrawn, a_external],
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
            "closed_at": "2026-12-02T00:00:00Z",
        },
        {
            "id": 102,
            "number": 2,
            "title": "Never-granted issue",
            "state": "closed",
            "user": a_none,
            "closed_by": a_none_login_only,
            "assignees": [a_none_login_only],
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
            "closed_at": "2026-12-02T00:00:00Z",
        },
        {
            "id": 103,
            "number": 3,
            "title": "Withdrawn issue",
            "state": "open",
            "user": a_withdrawn,
            "assignees": [],
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
        },
        {
            "id": 104,
            "number": 4,
            "title": "External issue",
            "state": "closed",
            "user": a_external,
            "closed_by": a_external_login_only,
            "assignees": [a_external],
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
            "closed_at": "2026-12-02T00:00:00Z",
        },
    ]
    prs = [
        {
            "id": 201,
            "number": 10,
            "title": "Active PR",
            "state": "open",
            "user": a_active,
            "base": {"ref": "main"},
            "head": {"sha": "1" * 40},
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
        },
        {
            "id": 202,
            "number": 11,
            "title": "PR 11",
            "state": "open",
            "user": a_none,
            "base": {"ref": "main"},
            "head": {"sha": "2" * 40},
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
        },
        {
            "id": 203,
            "number": 12,
            "title": "External PR",
            "state": "open",
            "user": a_external,
            "base": {"ref": "main"},
            "head": {"sha": "3" * 40},
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
        },
        {
            "id": 204,
            "number": 13,
            "title": "Bot PR",
            "state": "open",
            "user": a_bot,
            "base": {"ref": "main"},
            "head": {"sha": "4" * 40},
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-02T00:00:00Z",
        },
    ]
    reviews = {
        10: [
            {
                "id": 301,
                "user": a_active,
                "state": "APPROVED",
                "submitted_at": "2026-12-02T00:00:00Z",
            },
            {
                "id": 302,
                "user": a_none,
                "state": "COMMENTED",
                "submitted_at": "2026-12-02T00:00:00Z",
            },
            {
                "id": 303,
                "user": a_external,
                "state": "COMMENTED",
                "submitted_at": "2026-12-02T00:00:00Z",
            },
        ]
    }
    comments = {
        1: [
            {
                "id": 401,
                "user": a_active,
                "created_at": "2026-12-02T00:00:00Z",
                "updated_at": "2026-12-02T00:00:00Z",
            },
            {
                "id": 402,
                "user": a_none,
                "created_at": "2026-12-02T00:00:00Z",
                "updated_at": "2026-12-02T00:00:00Z",
            },
            {
                "id": 403,
                "user": a_external,
                "created_at": "2026-12-02T00:00:00Z",
                "updated_at": "2026-12-02T00:00:00Z",
            },
        ]
    }
    commits = [
        {
            "sha": "1" * 40,
            "author": a_active,
            "commit": {
                "author": {"name": "Active", "date": "2026-12-02T00:00:00Z"},
                "message": "feat: active",
            },
        },
        {
            "sha": "2" * 40,
            "author": a_none,
            "commit": {
                "author": {"name": "Never", "date": "2026-12-02T00:00:00Z"},
                "message": "feat: never",
            },
        },
        {
            "sha": "3" * 40,
            "author": a_external,
            "commit": {
                "author": {"name": "Ext", "date": "2026-12-02T00:00:00Z"},
                "message": "feat: ext",
            },
        },
    ]

    client = _FullBackfillFakeClient(
        issues=issues, prs=prs, reviews=reviews, comments=comments, commits=commits
    )
    res = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run(days=365)
    assert res.status == "ready"
    session.expire_all()

    issues_by_num = {
        i.number: i for i in session.exec(select(Issue).where(Issue.repo_id == repo.id)).all()
    }
    assert issues_by_num[1].author_login == "consented-user"
    assert issues_by_num[1].closed_by_login == "consented-user"
    assert issues_by_num[1].assignee_logins == ["consented-user"]
    assert issues_by_num[2].author_login is None
    assert issues_by_num[2].closed_by_login is None
    assert issues_by_num[2].assignee_logins == []
    assert issues_by_num[3].author_login is None
    assert issues_by_num[4].author_login is None
    assert issues_by_num[4].closed_by_login is None
    assert issues_by_num[4].assignee_logins == []

    prs_by_num = {
        p.number: p
        for p in session.exec(select(PullRequest).where(PullRequest.repo_id == repo.id)).all()
    }
    assert prs_by_num[10].author_login == "consented-user"
    assert prs_by_num[11].author_login is None
    assert prs_by_num[12].author_login is None
    assert prs_by_num[13].author_login == "dependabot[bot]"

    rev_by_id = {
        r.github_id: r.reviewer_login
        for r in session.exec(select(Review).where(Review.tenant_id == tenant.id)).all()
    }
    assert rev_by_id == {301: "consented-user", 302: None, 303: None}

    cmt_by_id = {
        c.github_id: c.author_login
        for c in session.exec(select(Comment).where(Comment.repo_id == repo.id)).all()
    }
    assert cmt_by_id == {401: "consented-user", 402: None, 403: None}

    commit_by_sha = {
        c.sha: c.author_login
        for c in session.exec(select(Commit).where(Commit.repo_id == repo.id)).all()
    }
    assert commit_by_sha == {"1" * 40: "consented-user", "2" * 40: None, "3" * 40: None}

    # Raw events must not leak unconsented logins.
    raw_dump = json.dumps(
        [
            ev.payload_json
            for ev in session.exec(select(RawEvent).where(RawEvent.repo_id == repo.id)).all()
        ]
    ).lower()
    for forbidden in ("never-granted", "withdrawn-user", "external-actor", "external-login-only"):
        assert forbidden not in raw_dump

    # Login-dependent views omit unattributed records cleanly without crashing.
    assert count_by_login([p.author_login for p in prs_by_num.values()]) == {"consented-user": 1}
    cmap = build_contribution_map([], True, [])
    assert cmap["members"] == []
    graph = build_graph(
        ["consented-user"],
        [
            (r.reviewer_login, prs_by_num[10].author_login)
            for r in session.exec(select(Review).where(Review.tenant_id == tenant.id)).all()
            if r.reviewer_login and prs_by_num[10].author_login
        ],
        [("consented-user", "backend")],
        [["backend"]],
    )
    assert any(n["id"] == "member:consented-user" for n in graph["nodes"])
    readiness = build_readiness_matrix(
        [
            PrFileFact(
                pr_number=p.number, path="backend/app/sample.py", author_login=p.author_login
            )
            for p in prs_by_num.values()
            if p.author_login
        ],
        [
            PrReviewFact(pr_number=10, reviewer_login=r.reviewer_login)
            for r in session.exec(select(Review).where(Review.tenant_id == tenant.id)).all()
            if r.reviewer_login
        ],
        ["consented-user"],
    )
    assert readiness["enabled"] is True

    # Granting later does NOT retroactively restore already-redacted records...
    grant_consent(session, tenant.id, never_granted.id, "ingestion")
    grant_consent(session, tenant.id, withdrawn.id, "ingestion")
    session.commit()
    session.expire_all()
    assert (
        session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.number == 2))
        .one()
        .author_login
        is None
    )
    assert (
        session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.number == 3))
        .one()
        .author_login
        is None
    )

    # ...and a subsequent sync records logins going forward for active grants.
    res2 = BackfillService(session, client, tenant_id=tenant.id, repo=repo).run(days=365)
    assert res2.status == "ready"
    session.expire_all()
    assert (
        session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.number == 2))
        .one()
        .author_login
        == "never-granted"
    )
    assert (
        session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.number == 3))
        .one()
        .author_login
        == "withdrawn-user"
    )
    # External non-member remains redacted.
    assert (
        session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.number == 4))
        .one()
        .author_login
        is None
    )


async def _inline(_delivery_id: str) -> bool:
    return False


def test_webhook_intake_and_replay_enforce_active_ingestion_consent(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo, _consented, never_granted, withdrawn = _seed_workspace(
        session, slug="optin-wh", install_id=9501, repo_gh_id=9502
    )
    monkeypatch.setattr(settings, "github_webhook_secret", _WEBHOOK_SECRET)
    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", _inline)

    def _post_issue(delivery: str, issue_id: int, number: int, actor: dict[str, Any]) -> None:
        payload = {
            "action": "opened",
            "installation": {"id": 9501},
            "repository": {"id": 9502},
            "sender": actor,
            "issue": {
                "id": issue_id,
                "number": number,
                "title": f"Webhook {number}",
                "state": "open",
                "user": actor,
                "assignees": [actor],
                "created_at": "2026-12-01T00:00:00Z",
                "updated_at": "2026-12-01T00:00:00Z",
            },
        }
        raw = json.dumps(payload).encode()
        resp = client.post(
            "/api/v1/webhooks/github",
            content=raw,
            headers={
                "X-GitHub-Event": "issues",
                "X-GitHub-Delivery": delivery,
                "X-Hub-Signature-256": _sign(raw),
            },
        )
        assert resp.status_code == 202

    _post_issue("optin-active", 501, 1, {"id": 9001, "login": "consented-user"})
    _post_issue("optin-none", 502, 2, {"id": 9002, "login": "never-granted"})
    _post_issue("optin-withdrawn", 503, 3, {"id": 9003, "login": "withdrawn-user"})
    _post_issue("optin-external", 504, 4, {"id": 9999, "login": "external-actor"})
    session.expire_all()

    by_num = {
        i.number: i for i in session.exec(select(Issue).where(Issue.repo_id == repo.id)).all()
    }
    assert by_num[1].author_login == "consented-user"
    assert by_num[2].author_login is None
    assert by_num[3].author_login is None
    assert by_num[4].author_login is None

    for delivery, forbidden in (
        ("optin-none", "never-granted"),
        ("optin-withdrawn", "withdrawn-user"),
        ("optin-external", "external-actor"),
    ):
        ev = session.exec(select(RawEvent).where(RawEvent.delivery_id == delivery)).one()
        assert forbidden not in json.dumps(ev.payload_json).lower()

    # Grant / re-grant and verify new webhook events record logins going forward.
    grant_consent(session, tenant.id, never_granted.id, "ingestion")
    grant_consent(session, tenant.id, withdrawn.id, "ingestion")
    session.commit()

    _post_issue("optin-none-after", 505, 5, {"id": 9002, "login": "never-granted"})
    _post_issue("optin-regrant-after", 506, 6, {"id": 9003, "login": "withdrawn-user"})
    session.expire_all()
    assert (
        session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.number == 5))
        .one()
        .author_login
        == "never-granted"
    )
    assert (
        session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.number == 6))
        .one()
        .author_login
        == "withdrawn-user"
    )

    # Replay path (process_raw_event) also blocks never-granted / external actors.
    replay_payload = {
        "action": "opened",
        "sender": {"id": 9999, "login": "external-actor"},
        "issue": {
            "id": 507,
            "number": 7,
            "title": "Replay external",
            "state": "open",
            "user": {"id": 9999, "login": "external-actor"},
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-01T00:00:00Z",
        },
    }
    ev = RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id="optin-replay-ext",
        event_type="issues",
        payload_json=replay_payload,
        payload_hash="a" * 64,
    )
    session.add(ev)
    session.commit()
    assert process_raw_event(session, ev) == "issue_upserted"
    session.commit()
    session.expire_all()
    assert (
        session.exec(select(Issue).where(Issue.repo_id == repo.id, Issue.number == 7))
        .one()
        .author_login
        is None
    )
    assert (
        "external-actor"
        not in json.dumps(
            session.exec(select(RawEvent).where(RawEvent.delivery_id == "optin-replay-ext"))
            .one()
            .payload_json
        ).lower()
    )


def test_unattributed_reviews_omitted_from_hhi_and_perception_gap_but_count_for_flow(
    client: TestClient, session: Session
) -> None:
    now = datetime.now(UTC)
    created = now - timedelta(hours=10)
    reviewed_at = now - timedelta(hours=6)

    # Metric-level: empty/blank reviewer_login (from Review.reviewer_login=None)
    # must be omitted from review_concentration_hhi while still counting toward
    # review_latency_hours and prs_awaiting_review.
    pr_facts = [
        PrFact(
            number=1,
            state="open",
            is_draft=False,
            created_at=created,
            last_activity_at=reviewed_at,
        )
    ]
    unattributed_reviews = [
        ReviewFact(pr_number=1, reviewer_login="", submitted_at=reviewed_at),
        ReviewFact(pr_number=1, reviewer_login="   ", submitted_at=reviewed_at),
    ]
    hhi_only_unattributed = review_concentration_hhi(unattributed_reviews, now)
    assert hhi_only_unattributed.value is None
    assert hhi_only_unattributed.n == 0
    assert review_latency_hours(pr_facts, unattributed_reviews, now).value == pytest.approx(4.0)
    assert prs_awaiting_review(pr_facts, unattributed_reviews, now).value == 0.0

    mixed_reviews = [
        *unattributed_reviews,
        ReviewFact(pr_number=1, reviewer_login="alice", submitted_at=reviewed_at),
        ReviewFact(pr_number=1, reviewer_login="bob", submitted_at=reviewed_at),
    ]
    hhi_mixed = review_concentration_hhi(mixed_reviews, now)
    assert hhi_mixed.n == 2
    assert hhi_mixed.value == pytest.approx(0.5)

    # API-level: /pulse/perception-gap omits Review(reviewer_login=None) rows.
    tenant, repo, consented, _never, _withdrawn = _seed_workspace(
        session, slug="optin-gap", install_id=9601, repo_gh_id=9602
    )
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=7001,
        number=1,
        title="PR 1",
        state="merged",
        author_login="consented-user",
        created_at=created,
        updated_at=reviewed_at,
        merged_at=reviewed_at,
    )
    session.add(pr)
    session.flush()
    session.add_all(
        [
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=8001,
                reviewer_login=None,
                state="APPROVED",
                submitted_at=reviewed_at,
            ),
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=8002,
                reviewer_login=None,
                state="COMMENTED",
                submitted_at=reviewed_at,
            ),
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=8003,
                reviewer_login="consented-user",
                state="APPROVED",
                submitted_at=reviewed_at,
            ),
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=8004,
                reviewer_login="   ",
                state="COMMENTED",
                submitted_at=reviewed_at,
            ),
        ]
    )
    session.commit()

    token = create_session_token(
        SessionData(
            github_id=consented.github_id,
            login=consented.login,
            tenant_slug=tenant.slug,
            role="owner",
        )
    )
    client.cookies.set(settings.session_cookie_name, token)
    resp = client.get(f"/api/v1/tenants/{tenant.slug}/pulse/perception-gap")
    assert resp.status_code == 200
    body = resp.json()
    assert body["reviews_counted"] == 1
    assert body["status"] == "insufficient_data"
