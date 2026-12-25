"""Contribution map tests (issue #43): symmetry, consent, bots, no scores."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.auth.session import SessionData, create_session_token
from app.contributions.service import CONSENT_VERSION, MAP_CONSENT_SCOPE
from app.models import (
    Commit,
    Consent,
    Installation,
    Issue,
    Member,
    PullRequest,
    Repository,
    Review,
    Tenant,
)

SLUG = "contribution-test"
NOW = datetime(2026, 12, 10, tzinfo=UTC)


def _login(client: TestClient, github_id: int, role: str) -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login="alice", tenant_slug=SLUG, role=role)
    )
    client.cookies.set("gpc_session", token)


def _member(
    session: Session,
    tenant: Tenant,
    github_id: int,
    login: str,
    consent: str,
) -> Member:
    member = Member(tenant_id=tenant.id, github_id=github_id, login=login, role="member")
    session.add(member)
    session.commit()
    session.refresh(member)
    if consent in ("granted", "withdrawn"):
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item=MAP_CONSENT_SCOPE,
                consent_version=CONSENT_VERSION,
                granted_at=NOW,
                withdrawn_at=NOW if consent == "withdrawn" else None,
            )
        )
        session.commit()
    return member


def _seed(session: Session, *, squash: bool = True) -> tuple[Tenant, Repository, Member]:
    tenant = Tenant(slug=SLUG, name=SLUG)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=9301, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9401,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    alice = _member(session, tenant, 9001, "alice", "granted")
    _member(session, tenant, 9002, "bob", "withdrawn")
    _member(session, tenant, 9003, "carol", "none")
    return tenant, repo, alice


def _pr(
    session: Session,
    tenant: Tenant,
    repo: Repository,
    github_id: int,
    author: str,
    merge_sha: str | None = None,
) -> PullRequest:
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=github_id,
        number=github_id % 10000,
        title=f"PR {github_id}",
        state="merged" if merge_sha else "open",
        author_login=author,
        created_at=NOW,
        updated_at=NOW,
        merged_at=NOW if merge_sha else None,
        merge_commit_sha=merge_sha,
    )
    session.add(pr)
    session.commit()
    session.refresh(pr)
    return pr


def _seed_activity(session: Session, tenant: Tenant, repo: Repository) -> None:
    pr1 = _pr(session, tenant, repo, 1001, "alice")
    _pr(session, tenant, repo, 1002, "alice", merge_sha="deadbeef")
    pr3 = _pr(session, tenant, repo, 1003, "bob")
    _pr(session, tenant, repo, 1004, "dependabot[bot]")
    # Peer reviews by alice on bob's PR #1003 count.
    for index in range(3):
        session.add(
            Review(
                tenant_id=tenant.id,
                pr_id=pr3.id,
                github_id=5000 + index,
                reviewer_login="alice",
                state="APPROVED",
                submitted_at=NOW,
            )
        )
    # Self-reply by alice on her own PR #1001 must NOT count as a review (#372).
    session.add(
        Review(
            tenant_id=tenant.id,
            pr_id=pr1.id,
            github_id=5099,
            reviewer_login="alice",
            state="COMMENTED",
            submitted_at=NOW,
        )
    )
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=7001,
            number=71,
            title="Closed issue",
            state="closed",
            author_login="bob",
            assignee_logins=["alice"],
            created_at=NOW,
            updated_at=NOW,
            closed_at=NOW,
        )
    )
    for sha in ("aaa111", "bbb222"):
        session.add(
            Commit(
                tenant_id=tenant.id,
                repo_id=repo.id,
                sha=sha,
                author_login="alice",
                committed_at=NOW,
                message_subject="work",
            )
        )
    session.commit()


def test_map_counts_consent_and_bot_rules(client: TestClient, session: Session) -> None:
    tenant, repo, _alice = _seed(session)
    _seed_activity(session, tenant, repo)
    _login(client, 9001, "owner")
    response = client.get(f"/api/v1/tenants/{SLUG}/contribution-map")
    assert response.status_code == 200
    body = response.json()
    assert [row["login"] for row in body["members"]] == ["alice"]
    assert body["members"][0] == {
        "login": "alice",
        "prs_opened": 2,
        "reviews": 3,
        "issues_closed": 1,
        "commits": 2,
    }
    assert body["commits_reliable"] is False
    assert "squash_merge_sha_not_in_stored_commits" in body["commits_unreliable_reasons"]


def test_payload_has_no_total_score_or_rank_fields(client: TestClient, session: Session) -> None:
    tenant, repo, _alice = _seed(session)
    _seed_activity(session, tenant, repo)
    _login(client, 9001, "owner")
    body = client.get(f"/api/v1/tenants/{SLUG}/contribution-map").json()
    assert set(body.keys()) == {"members", "commits_reliable", "commits_unreliable_reasons"}

    def collect_keys(node: object) -> set[str]:
        keys: set[str] = set()
        if isinstance(node, dict):
            for key, value in node.items():
                keys.add(str(key))
                keys.update(collect_keys(value))
        elif isinstance(node, list):
            for item in node:
                keys.update(collect_keys(item))
        return keys

    forbidden = {"total", "score", "rank", "ranking", "composite", "index", "percent"}
    assert collect_keys(body).isdisjoint(forbidden)


def test_same_payload_for_owner_member_and_viewer(client: TestClient, session: Session) -> None:
    tenant, repo, _alice = _seed(session)
    _seed_activity(session, tenant, repo)
    payloads = []
    for github_id, role in ((9001, "owner"), (9001, "member"), (9001, "viewer")):
        _login(client, github_id, role)
        payloads.append(client.get(f"/api/v1/tenants/{SLUG}/contribution-map").json())
    assert payloads[0] == payloads[1] == payloads[2]


def test_commits_reliable_when_merge_sha_is_stored(client: TestClient, session: Session) -> None:
    tenant, repo, _alice = _seed(session)
    _pr(session, tenant, repo, 2001, "alice", merge_sha="aaa111")
    session.add(
        Commit(
            tenant_id=tenant.id,
            repo_id=repo.id,
            sha="aaa111",
            author_login="alice",
            committed_at=NOW,
            message_subject="merged work",
        )
    )
    session.commit()
    _login(client, 9001, "owner")
    body = client.get(f"/api/v1/tenants/{SLUG}/contribution-map").json()
    assert body["commits_reliable"] is True
    assert body["commits_unreliable_reasons"] == []
