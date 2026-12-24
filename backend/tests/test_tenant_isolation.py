"""Two-tenant regression coverage for application-level isolation (Issue #46)."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.audit.service import AuditService
from app.auth.session import SessionData, create_session_token
from app.contributions.service import CONSENT_VERSION, MAP_CONSENT_SCOPE
from app.models import (
    Agreement,
    AuditLog,
    Comment,
    Commit,
    Consent,
    Finding,
    Installation,
    Intervention,
    Issue,
    Member,
    PrFile,
    PullRequest,
    PulseResponse,
    Repository,
    Review,
    Tenant,
)

SLUG_A = "isolation-a"
SLUG_B = "isolation-b"
AS_OF = datetime(2026, 12, 11, 12, tzinfo=UTC)
PULSE_WEEK = date(2026, 12, 7)


def _finding(session: Session, tenant: Tenant, repo: Repository) -> Finding:
    finding = Finding(
        tenant_id=tenant.id,
        repo_id=repo.id,
        rule_id="stale_pr",
        rule_version=1,
        severity="warning",
        confidence="medium",
        priority_score=70.0,
        status="open",
        title=f"Finding sentinel {tenant.slug}",
        description="Synthetic tenant-isolation fixture.",
        evidence_json={"tenant_marker": tenant.slug},
        metrics_json={"stale_pr_count": 1},
        dedupe_key=f"stale_pr@v1:{tenant.slug}",
        detected_at=AS_OF,
    )
    session.add(finding)
    session.commit()
    session.refresh(finding)
    return finding


def _seed_workspace(
    session: Session,
    slug: str,
    github_id: int,
    *,
    activity_count: int,
    pulse_score: int,
) -> dict[str, Any]:
    """Seed one valid tenant slice; both tenants reuse logins to test aggregate bleed."""
    tenant = Tenant(slug=slug, name=f"Synthetic {slug}")
    session.add(tenant)
    session.commit()

    installation = Installation(
        tenant_id=tenant.id,
        installation_id=github_id,
        account_login=f"synthetic-{slug}",
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=github_id + 1,
        full_name=f"synthetic/{slug}",
    )
    author = Member(tenant_id=tenant.id, github_id=github_id + 2, login="author")
    reviewer = Member(tenant_id=tenant.id, github_id=github_id + 3, login="reviewer")
    session.add_all([repo, author, reviewer])
    session.commit()
    session.refresh(repo)
    session.refresh(author)
    session.refresh(reviewer)
    for member in (author, reviewer):
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item=MAP_CONSENT_SCOPE,
                consent_version=CONSENT_VERSION,
                granted_at=AS_OF,
            )
        )

    issue_count = activity_count
    for index in range(issue_count):
        session.add(
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=github_id + 10 + index,
                number=100 + index,
                title=f"Issue {slug} {index}",
                state="closed",
                author_login="author",
                assignee_logins=["author"],
                created_at=AS_OF - timedelta(days=1),
                updated_at=AS_OF,
                closed_at=AS_OF - timedelta(hours=1),
            )
        )
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=github_id + 50,
            number=999,
            title=f"Stale issue sentinel {slug}",
            state="open",
            author_login="author",
            created_at=AS_OF - timedelta(days=30),
            updated_at=AS_OF - timedelta(days=1),
        )
    )

    prs: list[PullRequest] = []
    for index in range(activity_count):
        pr = PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=github_id + 100 + index,
            number=200 + index,
            title=f"PR {slug} {index}",
            state="merged",
            author_login="author",
            created_at=AS_OF - timedelta(hours=48),
            updated_at=AS_OF,
            merged_at=AS_OF - timedelta(hours=1),
            closed_at=AS_OF - timedelta(hours=1),
            merge_commit_sha=f"{github_id:x}{index:04x}",
        )
        prs.append(pr)
        session.add(pr)
    session.commit()
    for pr in prs:
        session.refresh(pr)
        session.add(
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=github_id + 200 + pr.number,
                reviewer_login="reviewer",
                state="APPROVED",
                submitted_at=AS_OF - timedelta(minutes=30),
            )
        )
        session.add(
            PrFile(
                tenant_id=tenant.id,
                repo_id=repo.id,
                pr_id=pr.id,
                path=f"{slug}/module.py",
                additions=1,
                deletions=0,
            )
        )
        session.add(
            Commit(
                tenant_id=tenant.id,
                repo_id=repo.id,
                sha=f"{github_id:x}{pr.number:04x}",
                author_login="author",
                committed_at=AS_OF - timedelta(hours=2),
                message_subject=f"Synthetic {slug}",
                pr_id=pr.id,
            )
        )
    for index in range(activity_count):
        session.add(
            Comment(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=github_id + 300 + index,
                parent_type="pr",
                parent_id=200 + index,
                author_login="reviewer",
                created_at=AS_OF - timedelta(minutes=20),
                updated_at=AS_OF - timedelta(minutes=10),
                body_length=12,
                has_code_block=False,
            )
        )
    if slug == SLUG_B:
        # Same issue number in another repository: a missing Comment.tenant_id
        # filter would make tenant A's stale issue appear recently active.
        session.add(
            Comment(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=github_id + 399,
                parent_type="issue",
                parent_id=999,
                author_login="reviewer",
                created_at=AS_OF - timedelta(minutes=2),
                updated_at=AS_OF - timedelta(minutes=1),
                body_length=8,
                has_code_block=False,
            )
        )
    session.add(
        Agreement(
            tenant_id=tenant.id,
            name=f"Agreement {slug}",
            metric_key="target_cycle_hours",
            comparator="<=",
            target=float(activity_count * 10),
            active_from=AS_OF.date(),
        )
    )
    session.add(
        Intervention(
            tenant_id=tenant.id,
            finding_id=None,
            action=f"Intervention {slug}",
            planned_at=None,
        )
    )
    for index in range(3):
        session.add(
            PulseResponse(
                tenant_id=tenant.id,
                week_start=PULSE_WEEK,
                respondent_key=f"{slug}-respondent-{index}",
                satisfaction=pulse_score,
                learning=pulse_score,
                support=pulse_score,
            )
        )
    session.commit()

    finding = _finding(session, tenant, repo)
    audit = AuditService(secret="tenant-isolation-test-secret")
    audit.append(
        session,
        tenant_id=tenant.id,
        actor_id=f"synthetic:{slug}",
        action=f"tenant.event.{slug}",
        resource=f"resource:{slug}",
    )
    session.commit()
    return {
        "tenant": tenant,
        "repo": repo,
        "author": author,
        "reviewer": reviewer,
        "finding": finding,
        "intervention": session.exec(
            select(Intervention).where(Intervention.tenant_id == tenant.id)
        ).one(),
    }


@pytest.fixture
def two_tenants(session: Session) -> dict[str, dict[str, Any]]:
    return {
        SLUG_A: _seed_workspace(session, SLUG_A, 8100, activity_count=1, pulse_score=5),
        SLUG_B: _seed_workspace(session, SLUG_B, 8200, activity_count=2, pulse_score=1),
    }


def _login(client: TestClient, slug: str, github_id: int = 8102) -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login="author", tenant_slug=slug, role="owner")
    )
    client.cookies.set("gpc_session", token)


def _metric_line(markdown: str, key: str) -> str:
    return next(line for line in markdown.splitlines() if line.startswith(f"| {key} |"))


def test_two_tenant_exports_isolate_issues_prs_reviews_and_comments(
    client: TestClient, two_tenants: dict[str, dict[str, Any]]
) -> None:
    for slug, expected_count in ((SLUG_A, 1), (SLUG_B, 2)):
        _login(client, slug, 8102 if slug == SLUG_A else 8202)
        response = client.get(
            f"/api/v1/tenants/{slug}/exports/progress.md",
            params={"as_of": AS_OF.replace(tzinfo=None).isoformat()},
        )
        assert response.status_code == 200
        body = response.text
        assert f"# Progress report: {slug}" in body
        assert _metric_line(body, "cycle_time_hours").split("|")[2].strip() == "47 hours"
        assert _metric_line(body, "cycle_time_hours").split("|")[3].strip() == str(expected_count)
        assert (
            _metric_line(body, "throughput_per_week").split("|")[2].strip()
            == str(expected_count) + " prs/week"
        )
        assert _metric_line(body, "review_latency_hours").split("|")[2].strip() == "47.5 hours"
        assert _metric_line(body, "review_latency_hours").split("|")[3].strip() == str(
            expected_count
        )
        expected_stale_issues = 1 if slug == SLUG_A else 0
        assert (
            _metric_line(body, "stale_issue_count").split("|")[2].strip()
            == str(expected_stale_issues) + " count"
        )
        assert f"Finding sentinel {SLUG_A if slug == SLUG_B else SLUG_B}" not in body


def test_contribution_aggregates_are_exact_in_both_tenant_directions(
    client: TestClient, two_tenants: dict[str, dict[str, Any]]
) -> None:
    for slug, count in ((SLUG_A, 1), (SLUG_B, 2)):
        _login(client, slug, 8102 if slug == SLUG_A else 8202)
        response = client.get(f"/api/v1/tenants/{slug}/contribution-map")
        assert response.status_code == 200
        assert response.json()["members"] == [
            {
                "login": "author",
                "prs_opened": count,
                "reviews": 0,
                "issues_closed": count,
                "commits": count,
            },
            {
                "login": "reviewer",
                "prs_opened": 0,
                "reviews": count,
                "issues_closed": 0,
                "commits": 0,
            },
        ]


def test_findings_list_and_foreign_acknowledgment_are_isolated(
    client: TestClient,
    session: Session,
    two_tenants: dict[str, dict[str, Any]],
) -> None:
    foreign = two_tenants[SLUG_B]["finding"]
    _login(client, SLUG_A)
    rows = client.get(f"/api/v1/tenants/{SLUG_A}/findings")
    assert rows.status_code == 200
    assert [row["id"] for row in rows.json()] == [str(two_tenants[SLUG_A]["finding"].id)]
    assert client.get(f"/api/v1/tenants/{SLUG_A}/findings/{foreign.id}").status_code == 404

    rejected = client.post(f"/api/v1/tenants/{SLUG_A}/findings/{foreign.id}/acknowledge")
    assert rejected.status_code == 404
    session.refresh(foreign)
    assert foreign.status == "open"
    assert (
        session.exec(select(AuditLog).where(AuditLog.action == "finding.acknowledged")).all() == []
    )


def test_audit_listing_and_hash_chain_are_tenant_scoped(
    client: TestClient,
    two_tenants: dict[str, dict[str, Any]],
) -> None:
    for slug in (SLUG_A, SLUG_B):
        _login(client, slug, 8102 if slug == SLUG_A else 8202)
        rows = client.get(f"/api/v1/tenants/{slug}/audit")
        assert rows.status_code == 200
        assert [row["action"] for row in rows.json()] == [f"tenant.event.{slug}"]
        verification = client.get(f"/api/v1/tenants/{slug}/audit/verify")
        assert verification.status_code == 200
        assert verification.json()["valid"] is True
        assert verification.json()["checked_entries"] == 1


def test_graph_readiness_coaching_and_pulse_are_tenant_scoped(
    client: TestClient,
    two_tenants: dict[str, dict[str, Any]],
) -> None:
    for slug, count, score in ((SLUG_A, 1, 5.0), (SLUG_B, 2, 1.0)):
        _login(client, slug, 8102 if slug == SLUG_A else 8202)
        graph = client.get(f"/api/v1/tenants/{slug}/collaboration-graph")
        assert graph.status_code == 200
        assert [node["id"] for node in graph.json()["nodes"] if node["kind"] == "module"] == [
            f"module:{slug}"
        ]

        readiness = client.get(f"/api/v1/tenants/{slug}/readiness-map")
        assert readiness.status_code == 200
        assert [row["module"] for row in readiness.json()["modules"]] == [slug]
        assert readiness.json()["modules"][0]["pr_count"] == count

        agreements = client.get(f"/api/v1/tenants/{slug}/agreements")
        assert agreements.status_code == 200
        assert [row["name"] for row in agreements.json()] == [f"Agreement {slug}"]
        interventions = client.get(f"/api/v1/tenants/{slug}/interventions")
        assert interventions.status_code == 200
        assert [row["action"] for row in interventions.json()] == [f"Intervention {slug}"]

        pulse = client.get(
            f"/api/v1/tenants/{slug}/pulse/aggregate",
            params={"week_start": PULSE_WEEK.isoformat()},
        )
        assert pulse.status_code == 200
        assert pulse.json()["respondents"] == 3
        assert pulse.json()["questions"]["satisfaction"]["mean"] == score


def test_session_authorization_rejects_other_workspace_and_invalid_auth(
    client: TestClient,
    two_tenants: dict[str, dict[str, Any]],
) -> None:
    assert client.get(f"/api/v1/tenants/{SLUG_A}/repos").status_code == 401
    client.cookies.set("gpc_session", "invalid-session-token")
    assert client.get(f"/api/v1/tenants/{SLUG_A}/repos").status_code == 401

    for slug, github_id in ((SLUG_A, 8102), (SLUG_B, 8202)):
        _login(client, slug, github_id)
        own_repos = client.get(f"/api/v1/tenants/{slug}/repos")
        assert own_repos.status_code == 200
        assert [row["full_name"] for row in own_repos.json()] == [f"synthetic/{slug}"]

    _login(client, SLUG_A)
    assert client.get(f"/api/v1/tenants/{SLUG_B}/repos").status_code == 403
    assert client.get(f"/api/v1/tenants/{SLUG_B}/findings").status_code == 403
    foreign_repo = two_tenants[SLUG_B]["repo"]
    rejected_sync = client.post(f"/api/v1/tenants/{SLUG_A}/repos/{foreign_repo.id}/sync")
    assert rejected_sync.status_code == 404
    foreign_intervention = two_tenants[SLUG_B]["intervention"]
    response = client.get(
        f"/api/v1/tenants/{SLUG_A}/interventions/{foreign_intervention.id}/effect"
    )
    assert response.status_code == 404
