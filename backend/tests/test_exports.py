"""Markdown export tests (issue #71): privacy and on-screen parity."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.auth.session import SessionData, create_session_token
from app.exports.service import render_progress_markdown
from app.metrics import PrFact, team_snapshot
from app.models import Finding, Installation, PullRequest, Repository, Tenant

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
SLUG = "export-test"


def _login(client: TestClient) -> None:
    token = create_session_token(
        SessionData(github_id=9001, login="owner1", tenant_slug=SLUG, role="owner")
    )
    client.cookies.set("gpc_session", token)


def test_renderer_numbers_match_snapshot_payload() -> None:
    prs = [
        PrFact(
            number=1,
            state="closed",
            is_draft=False,
            created_at=AS_OF - timedelta(days=30),
            merged_at=AS_OF - timedelta(days=30) + timedelta(hours=10),
        ),
        PrFact(
            number=2,
            state="closed",
            is_draft=False,
            created_at=AS_OF - timedelta(days=30),
            merged_at=AS_OF - timedelta(days=30) + timedelta(hours=20),
        ),
    ]
    metrics = team_snapshot(prs, [], [], AS_OF)
    markdown = render_progress_markdown(SLUG, AS_OF, metrics, [])
    cycle = next(m for m in metrics if m.key == "cycle_time_hours")
    assert cycle.value == 15.0
    assert "| cycle_time_hours | 15 hours | 2 | weak signal |" in markdown
    assert "No findings at this `as_of`." in markdown


def test_renderer_contains_no_person_identifiers() -> None:
    findings = [
        {
            "rule_id": "stale_pr",
            "severity": "warning",
            "status": "open",
            "priority_score": 70.0,
            "detected_at": AS_OF.isoformat(),
            "title": "Stale open pull requests",
        }
    ]
    markdown = render_progress_markdown(SLUG, AS_OF, [], findings)
    assert "stale_pr" in markdown
    assert "alice" not in markdown.lower()
    assert "@" not in markdown


def test_endpoint_export_matches_metrics_and_hides_logins(
    client: TestClient, session: Session
) -> None:
    tenant = Tenant(slug=SLUG, name=SLUG)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=9901, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9951,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    created = AS_OF - timedelta(days=30)
    for github_id, hours in ((6001, 10), (6002, 20)):
        session.add(
            PullRequest(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=github_id,
                number=github_id % 10000,
                title="Work",
                state="closed",
                author_login="alice-secret-login",
                created_at=created,
                updated_at=created + timedelta(hours=hours),
                merged_at=created + timedelta(hours=hours),
            )
        )
    session.add(
        Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="stale_pr",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=70.0,
            status="open",
            title="Stale open pull requests",
            description="1 stale PR.",
            evidence_json={"stale_pr_count": 1.0},
            metrics_json={"stale_pr_count": 1.0},
            dedupe_key="stale_pr@v1:team",
            detected_at=AS_OF - timedelta(days=1),
        )
    )
    session.commit()

    _login(client)
    response = client.get(
        f"/api/v1/tenants/{SLUG}/exports/progress.md",
        params={"as_of": AS_OF.isoformat()},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    body = response.text
    assert "| cycle_time_hours | 15 hours | 2 | weak signal |" in body
    assert "| stale_pr | warning | open | 70 |" in body
    assert "alice-secret-login" not in body
    assert "alice" not in body.lower()
    assert "@" not in body
