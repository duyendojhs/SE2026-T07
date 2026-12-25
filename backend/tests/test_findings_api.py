"""Findings API tests (issue #42): isolation, privacy, idempotent ack."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth.session import SessionData, create_session_token
from app.models import (
    AuditLog,
    Finding,
    Installation,
    Issue,
    PullRequest,
    Repository,
    Review,
    Tenant,
)
from app.rules.runner import run_rules_for_tenant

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


def test_acknowledge_is_idempotent_and_audited_once(client: TestClient, session: Session) -> None:
    finding_a, _ = _seed_two_tenants(session)
    _login(client, SLUG_A, 9001)
    first = client.post(f"/api/v1/tenants/{SLUG_A}/findings/{finding_a.id}/acknowledge")
    assert first.status_code == 200
    assert first.json()["status"] == "acknowledged"
    second = client.post(f"/api/v1/tenants/{SLUG_A}/findings/{finding_a.id}/acknowledge")
    assert second.status_code == 200
    assert second.json()["status"] == "acknowledged"
    audits = session.exec(select(AuditLog).where(AuditLog.action == "finding.acknowledged")).all()
    assert len(audits) == 1


def test_resolved_finding_cannot_be_acknowledged(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed(session, SLUG_A, 9101)
    finding = _finding(session, tenant, repo, status="resolved")
    finding.resolved_at = datetime(2026, 12, 12, tzinfo=UTC)
    session.add(finding)
    session.commit()
    session.refresh(finding)
    resolved_at = finding.resolved_at
    invalidated: list[uuid.UUID] = []
    monkeypatch.setattr("app.api.findings.invalidate_dashboard_cache", invalidated.append)
    _login(client, SLUG_A, 9001)

    response = client.post(f"/api/v1/tenants/{SLUG_A}/findings/{finding.id}/acknowledge")

    assert response.status_code == 409
    assert response.json() == {"detail": "This finding is already resolved."}
    session.refresh(finding)
    assert (finding.status, finding.resolved_at) == ("resolved", resolved_at)
    assert session.exec(select(AuditLog)).all() == []
    assert invalidated == []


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


def test_review_depth_list_and_detail_keep_authoritative_repository_links(
    client: TestClient, session: Session
) -> None:
    tenant = Tenant(slug="review-links", name="Review links")
    session.add(tenant)
    session.commit()
    installation = Installation(tenant_id=tenant.id, installation_id=9301, account_login="org")
    session.add(installation)
    session.commit()
    repo_a = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9302,
        full_name="org/a",
    )
    repo_b = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9303,
        full_name="org/b",
    )
    session.add_all([repo_a, repo_b])
    session.commit()

    created_at = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    pr_a = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo_a.id,
        github_id=9304,
        number=12,
        title="Synthetic PR A",
        state="open",
        created_at=created_at,
        updated_at=created_at,
        additions=20,
    )
    pr_b = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo_b.id,
        github_id=9305,
        number=12,
        title="Synthetic PR B",
        state="open",
        created_at=created_at,
        updated_at=created_at,
        additions=500,
    )
    session.add_all([pr_a, pr_b])
    session.commit()
    session.add_all(
        [
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=github_id,
                reviewer_login="reviewer",
                state="APPROVED",
                submitted_at=created_at + timedelta(minutes=3),
            )
            for pr, github_id in ((pr_a, 9306), (pr_b, 9307))
        ]
    )
    session.commit()

    result = run_rules_for_tenant(session, tenant.id, as_of=created_at + timedelta(days=1))
    session.commit()
    assert result.created == 1

    _login(client, tenant.slug, 9301)
    listing = client.get(f"/api/v1/tenants/{tenant.slug}/findings")
    assert listing.status_code == 200
    review_rows = [row for row in listing.json() if row["rule_id"] == "review_too_fast"]
    assert len(review_rows) == 1
    assert review_rows[0]["evidence_links"] == ["https://github.com/org/b/pull/12"]
    assert review_rows[0]["evidence"]["pr_number"] == 12
    assert "repo_id" not in review_rows[0]["evidence"]

    detail = client.get(f"/api/v1/tenants/{tenant.slug}/findings/{review_rows[0]['id']}")
    assert detail.status_code == 200
    assert detail.json()["evidence_links"] == ["https://github.com/org/b/pull/12"]


def test_legacy_review_depth_finding_without_repository_provenance_has_no_link(
    client: TestClient, session: Session
) -> None:
    tenant, repo = _seed(session, "legacy-review", 9401)
    legacy = Finding(
        tenant_id=tenant.id,
        repo_id=repo.id,
        rule_id="review_too_fast",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=65,
        status="acknowledged",
        title="Fast approval for a large PR",
        description="Legacy evidence has no repository provenance",
        evidence_json={"pr_number": 12},
        metrics_json={"n": 1},
        dedupe_key="review_too_fast@v1:team:pr-12",
        detected_at=datetime(2026, 12, 10, tzinfo=UTC),
    )
    session.add(legacy)
    session.commit()
    _login(client, tenant.slug, 9401)

    response = client.get(f"/api/v1/tenants/{tenant.slug}/findings/{legacy.id}")

    assert response.status_code == 200
    assert response.json()["evidence_links"] == []


def test_review_depth_legacy_identity_controls_list_and_detail_evidence_links(
    client: TestClient, session: Session
) -> None:
    tenant, repo = _seed(session, "review-identity-links", 9501)
    scoped_key = f"review_too_fast@v1:team:repo-{repo.id}:pr-15"
    rows = [
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Legacy metrics-only PR number",
            description="No repository provenance is available.",
            evidence_json={"changed_lines": 500},
            metrics_json={"pr_number": 11},
            dedupe_key="review_too_fast@v1:team:pr-11",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Legacy evidence-only PR number",
            description="No repository provenance is available.",
            evidence_json={"pr_number": 13},
            metrics_json={"n": 1},
            dedupe_key="review_too_fast@v1:team:pr-13",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Legacy metrics-only PR number with provenance",
            description="The key and explicit repository identify the PR.",
            evidence_json={"repo_full_name": "org/b"},
            metrics_json={"pr_number": 12},
            dedupe_key="review_too_fast@v1:team:pr-12",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Legacy with reliable repository provenance",
            description="The key supplies the canonical PR number.",
            evidence_json={"pr_number": 14, "repo_full_name": "org/b"},
            metrics_json={"pr_number": 99},
            dedupe_key="review_too_fast@v1:team:pr-14",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Scoped repository identity",
            description="The new key supplies repository and PR identity.",
            evidence_json={"pr_number": 15},
            metrics_json={"pr_number": 999},
            dedupe_key=scoped_key,
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Malformed legacy key",
            description="Malformed keys must not fall back to repository identity.",
            evidence_json={"pr_number": 16},
            metrics_json={"n": 1},
            dedupe_key="review_too_fast@v1:team:pr-x",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Version-mismatched legacy key",
            description="Mismatched versions must not emit links.",
            evidence_json={"pr_number": 17, "repo_full_name": "org/b"},
            metrics_json={"n": 1},
            dedupe_key="review_too_fast@v2:team:pr-17",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Unrelated dedupe key",
            description="Unrelated keys must not be interpreted as review-depth identities.",
            evidence_json={"pr_number": 18},
            metrics_json={"n": 1},
            dedupe_key="unrelated@v1:team:pr-18",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="review_too_fast",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=65,
            status="open",
            title="Scoped repository mismatch",
            description="The key and foreign key must agree.",
            evidence_json={"pr_number": 19},
            metrics_json={"n": 1},
            dedupe_key="review_too_fast@v1:team:repo-00000000-0000-0000-0000-000000000001:pr-19",
            detected_at=datetime(2026, 12, 10, tzinfo=UTC),
        ),
    ]
    session.add_all(rows)
    session.commit()
    _login(client, tenant.slug, 9501)

    expected = {
        "review_too_fast@v1:team:pr-11": [],
        "review_too_fast@v1:team:pr-13": [],
        "review_too_fast@v1:team:pr-12": ["https://github.com/org/b/pull/12"],
        "review_too_fast@v1:team:pr-14": ["https://github.com/org/b/pull/14"],
        scoped_key: [f"https://github.com/{repo.full_name}/pull/15"],
        "review_too_fast@v1:team:pr-x": [],
        "review_too_fast@v2:team:pr-17": [],
        "unrelated@v1:team:pr-18": [],
        "review_too_fast@v1:team:repo-00000000-0000-0000-0000-000000000001:pr-19": [],
    }
    response = client.get(
        f"/api/v1/tenants/{tenant.slug}/findings", params={"rule_id": "review_too_fast"}
    )
    assert response.status_code == 200
    listed = {row["dedupe_key"]: row for row in response.json()}
    assert {key: row["evidence_links"] for key, row in listed.items()} == expected

    for finding in rows:
        detail = client.get(f"/api/v1/tenants/{tenant.slug}/findings/{finding.id}")
        assert detail.status_code == 200
        assert detail.json()["evidence_links"] == expected[finding.dedupe_key]


def test_stale_issue_and_pr_findings_emit_github_evidence_links(
    client: TestClient, session: Session
) -> None:
    tenant, repo = _seed(session, "findings-stale-links", 9601)
    as_of = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    session.add_all(
        [
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=96101,
                number=41,
                title="Oldest stale issue",
                state="open",
                created_at=as_of - timedelta(days=30),
                updated_at=as_of - timedelta(days=30),
            ),
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=96102,
                number=42,
                title="Newer stale issue",
                state="open",
                created_at=as_of - timedelta(days=20),
                updated_at=as_of - timedelta(days=20),
            ),
            PullRequest(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=96201,
                number=77,
                title="Stale PR",
                state="open",
                created_at=as_of - timedelta(days=25),
                updated_at=as_of - timedelta(days=25),
            ),
        ]
    )
    session.commit()

    run_rules_for_tenant(session, tenant.id, as_of=as_of)
    session.commit()

    _login(client, tenant.slug, 9601)
    response = client.get(f"/api/v1/tenants/{tenant.slug}/findings")
    assert response.status_code == 200
    by_rule = {row["rule_id"]: row for row in response.json()}
    assert by_rule["stale_issue"]["evidence_links"] == [
        f"https://github.com/{repo.full_name}/issues/41",
        f"https://github.com/{repo.full_name}/issues/42",
    ]
    assert by_rule["stale_pr"]["evidence_links"] == [
        f"https://github.com/{repo.full_name}/pull/77",
    ]
