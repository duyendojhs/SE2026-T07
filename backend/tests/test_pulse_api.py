"""Pulse API: pseudonymous submission, suppression, Perception Gap (#67, ADR-011)."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.auth.session import SessionData, create_session_token
from app.models import (
    Agreement,
    Installation,
    Member,
    PullRequest,
    PulseResponse,
    Repository,
    Review,
    Tenant,
)


def _seed(session: Session, slug: str = "pulse-test") -> tuple[Tenant, Repository, list[Member]]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    members = [
        Member(tenant_id=tenant.id, github_id=9101, login="owner1", role="owner"),
        Member(tenant_id=tenant.id, github_id=9102, login="member1", role="member"),
        Member(tenant_id=tenant.id, github_id=9103, login="member2", role="member"),
    ]
    session.add_all(members)
    installation = Installation(
        tenant_id=tenant.id, installation_id=778, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=889,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    for member in members:
        session.refresh(member)
    return tenant, repo, members


def _login(client: TestClient, slug: str, github_id: int, login: str, role: str) -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login=login, tenant_slug=slug, role=role)
    )
    client.cookies.set("gpc_session", token)


def _seed_pr(
    session: Session, tenant: Tenant, repo: Repository, github_id: int,
    merged_at: datetime, cycle_hours: float,
) -> PullRequest:
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=github_id,
        number=github_id % 100000,
        title=f"PR {github_id}",
        state="merged",
        author_login="alice",
        created_at=merged_at - timedelta(hours=cycle_hours),
        updated_at=merged_at,
        merged_at=merged_at,
    )
    session.add(pr)
    session.commit()
    session.refresh(pr)
    return pr


def test_submit_hides_respondent_key_and_dedupes(
    client: TestClient, session: Session
) -> None:
    _tenant, _repo, members = _seed(session)
    _login(client, "pulse-test", 9102, "member1", "member")

    payload = {"satisfaction": 4, "learning": 5, "support": 3}
    first = client.post("/api/v1/tenants/pulse-test/pulse/responses", json=payload)
    assert first.status_code == 201
    body_text = first.text
    assert "respondent_key" not in body_text

    row = session.exec(select(PulseResponse)).one()
    expected_key = respondent_key_for(members[1].id, row.week_start)
    assert row.respondent_key == expected_key
    assert expected_key not in body_text
    assert str(members[1].id) not in body_text

    second = client.post("/api/v1/tenants/pulse-test/pulse/responses", json=payload)
    assert second.status_code == 409


def test_viewer_cannot_submit(client: TestClient, session: Session) -> None:
    _seed(session, slug="pulse-viewer")
    _login(client, "pulse-viewer", 9103, "member2", "viewer")
    response = client.post(
        "/api/v1/tenants/pulse-viewer/pulse/responses",
        json={"satisfaction": 3, "learning": 3, "support": 3},
    )
    assert response.status_code == 403


def test_aggregate_suppresses_below_three(client: TestClient, session: Session) -> None:
    tenant, _repo, _members = _seed(session, slug="pulse-agg")
    week = datetime(2026, 10, 5, tzinfo=UTC).date()
    week = week - timedelta(days=week.weekday())
    for i, answers in enumerate([(5, 4, 3), (4, 4, 4)]):
        session.add(
            PulseResponse(
                tenant_id=tenant.id,
                week_start=week,
                respondent_key=f"key-{i}",
                satisfaction=answers[0],
                learning=answers[1],
                support=answers[2],
            )
        )
    session.commit()

    _login(client, "pulse-agg", 9101, "owner1", "owner")
    suppressed = client.get(
        "/api/v1/tenants/pulse-agg/pulse/aggregate", params={"week_start": week.isoformat()}
    )
    assert suppressed.status_code == 200
    payload = suppressed.json()
    assert payload["respondents"] == 2
    assert payload["suppressed"] is True
    assert payload["questions"]["satisfaction"]["mean"] is None
    assert "key-0" not in suppressed.text

    session.add(
        PulseResponse(
            tenant_id=tenant.id,
            week_start=week,
            respondent_key="key-2",
            satisfaction=3,
            learning=2,
            support=5,
        )
    )
    session.commit()
    measured = client.get(
        "/api/v1/tenants/pulse-agg/pulse/aggregate", params={"week_start": week.isoformat()}
    )
    payload = measured.json()
    assert payload["suppressed"] is False
    assert payload["questions"]["satisfaction"]["mean"] == 4.0
    assert payload["questions"]["support"]["mean"] == 4.0


def test_perception_gap_insufficient_then_measured(
    client: TestClient, session: Session
) -> None:
    tenant, repo, _members = _seed(session, slug="pulse-gap")
    _login(client, "pulse-gap", 9101, "owner1", "owner")

    empty = client.get("/api/v1/tenants/pulse-gap/pulse/perception-gap")
    assert empty.status_code == 200
    assert empty.json()["status"] == "insufficient_data"

    session.add(
        Agreement(
            tenant_id=tenant.id,
            name="Target cycle",
            metric_key="target_cycle_hours",
            comparator="<=",
            target=96.0,
            active_from=datetime.now(UTC).date() - timedelta(days=30),
        )
    )
    session.commit()

    now = datetime.now(UTC)
    prs = [
        _seed_pr(session, tenant, repo, 8001 + i, now - timedelta(days=2), 48)
        for i in range(5)
    ]
    for pr, reviewer, count in ((prs[0], "alice", 3), (prs[1], "bob", 2)):
        for j in range(count):
            session.add(
                Review(
                    tenant_id=tenant.id,
                    pr_id=pr.id,
                    github_id=60000 + len(reviewer) * 100 + j + (0 if reviewer == "alice" else 50),
                    reviewer_login=reviewer,
                    state="APPROVED",
                    submitted_at=now - timedelta(days=1),
                )
            )
    session.commit()

    measured = client.get("/api/v1/tenants/pulse-gap/pulse/perception-gap")
    body = measured.json()
    assert body["status"] == "measured"
    assert body["target_source"] == "agreement"
    assert body["median_cycle_hours"] == 48.0
    assert body["flow_score"] == 0.5
    assert body["hhi"] == 0.52
    assert body["collab_score"] == 0.48
    assert body["composite"] == 0.49
