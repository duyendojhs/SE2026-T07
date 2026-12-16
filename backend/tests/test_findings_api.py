"""Findings API tests (issue #42): isolation, privacy, idempotent ack."""

import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth.session import SessionData, create_session_token
from app.models import AuditLog, Finding, Installation, Repository, Tenant

SLUG_A = "findings-a"
SLUG_B = "findings-b"


def _seed(session: Session, slug: str, github_id: int) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=github_id, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=github_id + 1,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    return tenant, repo


def _login(client: TestClient, slug: str, github_id: int, role: str = "owner") -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login="owner1", tenant_slug=slug, role=role)
    )
    client.cookies.set("gpc_session", token)


def _finding(
    session: Session,
    tenant: Tenant,
    repo: Repository,
    rule_id: str = "stale_pr",
    severity: str = "warning",
    priority: float = 70.0,
    status: str = "open",
) -> Finding:
    finding = Finding(
        tenant_id=tenant.id,
        repo_id=repo.id,
        rule_id=rule_id,
        rule_version=1,
        severity=severity,
        confidence="medium",
        priority_score=priority,
        status=status,
        title="Stale open pull requests",
        description="1 stale PR.",
        evidence_json={"stale_pr_count": 1.0, "pr_number": 12},
        metrics_json={"stale_pr_count": 1.0},
        dedupe_key=f"{rule_id}@v1:team:{uuid.uuid4().hex[:8]}",
        detected_at=datetime(2026, 12, 10, tzinfo=UTC),
    )
    session.add(finding)
    session.commit()
    session.refresh(finding)
    return finding


def _seed_two_tenants(session: Session) -> tuple[Finding, Finding]:
    tenant_a, repo_a = _seed(session, SLUG_A, 9101)
    tenant_b, repo_b = _seed(session, SLUG_B, 9201)
    finding_a = _finding(session, tenant_a, repo_a)
    finding_b = _finding(session, tenant_b, repo_b, rule_id="wip_limit", priority=90.0)
    return finding_a, finding_b


def test_list_returns_only_session_tenant_findings(client: TestClient, session: Session) -> None:
    finding_a, _ = _seed_two_tenants(session)
    _login(client, SLUG_A, 9001)
    response = client.get(f"/api/v1/tenants/{SLUG_A}/findings")
    assert response.status_code == 200
    rows = response.json()
    assert [row["id"] for row in rows] == [str(finding_a.id)]


def test_detail_cross_tenant_is_404(client: TestClient, session: Session) -> None:
    _, finding_b = _seed_two_tenants(session)
    _login(client, SLUG_A, 9001)
    response = client.get(f"/api/v1/tenants/{SLUG_A}/findings/{finding_b.id}")
    assert response.status_code == 404


def test_list_filters_by_status_severity_rule(client: TestClient, session: Session) -> None:
    tenant_a, repo_a = _seed(session, SLUG_A, 9101)
    _finding(session, tenant_a, repo_a)
    _finding(session, tenant_a, repo_a, rule_id="wip_limit", severity="high", status="open")
    _finding(
        session, tenant_a, repo_a, rule_id="stale_pr", severity="warning", status="acknowledged"
    )
    _login(client, SLUG_A, 9001)
    by_status = client.get(f"/api/v1/tenants/{SLUG_A}/findings", params={"status": "open"})
    assert by_status.status_code == 200
    assert len(by_status.json()) == 2
    by_rule = client.get(
        f"/api/v1/tenants/{SLUG_A}/findings", params={"rule_id": "stale_pr", "status": "open"}
    )
    assert len(by_rule.json()) == 1


def test_detail_contains_evidence_metrics_and_links(client: TestClient, session: Session) -> None:
    finding_a, _ = _seed_two_tenants(session)
    _login(client, SLUG_A, 9001)
    response = client.get(f"/api/v1/tenants/{SLUG_A}/findings/{finding_a.id}")
    assert response.status_code == 200
    body = response.json()
    assert body["evidence"] == {"stale_pr_count": 1.0, "pr_number": 12}
    assert body["metrics"] == {"stale_pr_count": 1.0}
    assert body["evidence_links"] == ["https://github.com/duyendojhs/SE2026-T07/pull/12"]


def test_response_contains_no_person_fields(client: TestClient, session: Session) -> None:
    finding_a, _ = _seed_two_tenants(session)
    _login(client, SLUG_A, 9001)
    body = client.get(f"/api/v1/tenants/{SLUG_A}/findings/{finding_a.id}").json()
    # No per-person keys at any depth and no identity values.
    keys: set[str] = set()

    def walk(value: object) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                keys.add(str(key).lower())
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(body)
    for forbidden in (
        "login",
        "author",
        "reviewer",
        "rank",
        "assignee",
        "email",
        "author_login",
        "reviewer_login",
        "score",
        "points",
    ):
        assert forbidden not in keys
    payload = repr(body).lower()
    assert "owner1" not in payload
    assert "github_id" not in payload


def test_acknowledge_is_idempotent_and_audited_once(
    client: TestClient, session: Session
) -> None:
    finding_a, _ = _seed_two_tenants(session)
    _login(client, SLUG_A, 9001)
    first = client.post(f"/api/v1/tenants/{SLUG_A}/findings/{finding_a.id}/acknowledge")
    assert first.status_code == 200
    assert first.json()["status"] == "acknowledged"
    second = client.post(f"/api/v1/tenants/{SLUG_A}/findings/{finding_a.id}/acknowledge")
    assert second.status_code == 200
    assert second.json()["status"] == "acknowledged"
    audits = session.exec(
        select(AuditLog).where(AuditLog.action == "finding.acknowledged")
    ).all()
    assert len(audits) == 1


def test_viewer_cannot_acknowledge(client: TestClient, session: Session) -> None:
    finding_a, _ = _seed_two_tenants(session)
    _login(client, SLUG_A, 9002, role="viewer")
    response = client.post(f"/api/v1/tenants/{SLUG_A}/findings/{finding_a.id}/acknowledge")
    assert response.status_code == 403


def test_acknowledge_cross_tenant_is_404(client: TestClient, session: Session) -> None:
    _, finding_b = _seed_two_tenants(session)
    _login(client, SLUG_A, 9001)
    response = client.post(f"/api/v1/tenants/{SLUG_A}/findings/{finding_b.id}/acknowledge")
    assert response.status_code == 404
