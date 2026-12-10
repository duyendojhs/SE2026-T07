"""Collaboration graph tests (issue #63): exact counts, bots, no scores."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.auth.session import SessionData, create_session_token
from app.contributions.service import CONSENT_VERSION, MAP_CONSENT_SCOPE
from app.models import (
    Consent,
    Installation,
    Member,
    PrFile,
    PullRequest,
    Repository,
    Review,
    Tenant,
)

SLUG = "graph-test"
NOW = datetime(2026, 12, 10, tzinfo=UTC)


def _login(client: TestClient, role: str = "owner") -> None:
    token = create_session_token(
        SessionData(github_id=9001, login="alice", tenant_slug=SLUG, role=role)
    )
    client.cookies.set("gpc_session", token)


def _member(session: Session, tenant: Tenant, github_id: int, login: str, consent: bool) -> None:
    member = Member(tenant_id=tenant.id, github_id=github_id, login=login, role="member")
    session.add(member)
    session.commit()
    session.refresh(member)
    if consent:
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item=MAP_CONSENT_SCOPE,
                consent_version=CONSENT_VERSION,
                granted_at=NOW,
            )
        )
        session.commit()


def _seed(session: Session) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=SLUG, name=SLUG)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=9501, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9601,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    _member(session, tenant, 9001, "alice", True)
    _member(session, tenant, 9002, "bob", True)
    _member(session, tenant, 9003, "carol", False)
    return tenant, repo


def _pr(session: Session, tenant: Tenant, repo: Repository, github_id: int, author: str) -> PullRequest:
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=github_id,
        number=github_id % 10000,
        title=f"PR {github_id}",
        state="open",
        author_login=author,
        created_at=NOW,
        updated_at=NOW,
    )
    session.add(pr)
    session.commit()
    session.refresh(pr)
    return pr


def _review(
    session: Session, tenant: Tenant, pr: PullRequest, github_id: int, reviewer: str
) -> None:
    session.add(
        Review(
            tenant_id=tenant.id,
            pr_id=pr.id,
            github_id=github_id,
            reviewer_login=reviewer,
            state="COMMENTED",
            submitted_at=NOW,
        )
    )
    session.commit()


def _file(session: Session, tenant: Tenant, repo: Repository, pr: PullRequest, path: str) -> None:
    session.add(
        PrFile(
            tenant_id=tenant.id,
            repo_id=repo.id,
            pr_id=pr.id,
            path=path,
            additions=1,
            deletions=0,
        )
    )
    session.commit()


def _edge_tuples(body: dict) -> set[tuple[str, str, str, int]]:
    return {
        (edge["source"], edge["target"], edge["kind"], edge["count"]) for edge in body["edges"]
    }


def test_graph_matches_fixture_counts_exactly(client: TestClient, session: Session) -> None:
    tenant, repo = _seed(session)
    pr1 = _pr(session, tenant, repo, 3001, "alice")
    pr2 = _pr(session, tenant, repo, 3002, "bob")
    pr3 = _pr(session, tenant, repo, 3003, "alice")
    _file(session, tenant, repo, pr1, "backend/app/main.py")
    _file(session, tenant, repo, pr1, "frontend/src/page.tsx")
    _file(session, tenant, repo, pr2, "backend/app/api.py")
    _file(session, tenant, repo, pr3, "backend/app/models.py")
    _file(session, tenant, repo, pr3, "docs/adr/x.md")
    _review(session, tenant, pr1, 8001, "bob")
    _review(session, tenant, pr1, 8002, "bob")
    _review(session, tenant, pr2, 8003, "alice")
    _review(session, tenant, pr1, 8004, "dependabot[bot]")
    _review(session, tenant, pr1, 8005, "carol")

    _login(client)
    body = client.get(f"/api/v1/tenants/{SLUG}/collaboration-graph").json()
    assert [node["id"] for node in body["nodes"]] == [
        "member:alice",
        "member:bob",
        "module:backend",
        "module:docs",
        "module:frontend",
    ]
    assert _edge_tuples(body) == {
        ("member:bob", "member:alice", "review", 2),
        ("member:alice", "member:bob", "review", 1),
        ("member:alice", "module:backend", "authored_in_module", 2),
        ("member:alice", "module:frontend", "authored_in_module", 1),
        ("member:alice", "module:docs", "authored_in_module", 1),
        ("member:bob", "module:backend", "authored_in_module", 1),
        ("module:backend", "module:frontend", "co_change", 1),
        ("module:backend", "module:docs", "co_change", 1),
    }


def test_graph_has_no_score_or_centrality_fields(client: TestClient, session: Session) -> None:
    tenant, repo = _seed(session)
    _pr(session, tenant, repo, 3001, "alice")
    _login(client)
    body = client.get(f"/api/v1/tenants/{SLUG}/collaboration-graph").json()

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

    forbidden = {"score", "rank", "ranking", "centrality", "betweenness", "total"}
    assert collect_keys(body).isdisjoint(forbidden)
    for node in body["nodes"]:
        assert set(node.keys()) == {"id", "kind", "label"}
    for edge in body["edges"]:
        assert set(edge.keys()) == {"source", "target", "kind", "count"}


def test_graph_without_pr_files_has_member_nodes_only(
    client: TestClient, session: Session
) -> None:
    tenant, repo = _seed(session)
    pr1 = _pr(session, tenant, repo, 3001, "alice")
    _review(session, tenant, pr1, 8001, "bob")
    _login(client, role="viewer")
    body = client.get(f"/api/v1/tenants/{SLUG}/collaboration-graph").json()
    assert [node["id"] for node in body["nodes"]] == ["member:alice", "member:bob"]
    assert _edge_tuples(body) == {("member:bob", "member:alice", "review", 1)}
