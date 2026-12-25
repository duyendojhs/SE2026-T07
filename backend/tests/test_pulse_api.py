"""Pulse API: pseudonymous submission, suppression, Perception Gap (#67, ADR-011)."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.pulse import _current_week_start, respondent_key_for
from app.auth.session import SessionData, create_session_token
from app.consents.service import CONSENT_VERSION, SCOPE_PULSE
from app.models import (
    Agreement,
    Consent,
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
    session: Session,
    tenant: Tenant,
    repo: Repository,
    github_id: int,
    merged_at: datetime,
    cycle_hours: float,
) -> PullRequest:
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=github_id,
        number=github_id % 100000,
        title=f"PR {github_id}",
        state="merged",
        author_login="dave",
        created_at=merged_at - timedelta(hours=cycle_hours),
        updated_at=merged_at,
        merged_at=merged_at,
    )
    session.add(pr)
    session.commit()
    session.refresh(pr)
    return pr


def _grant_pulse(session: Session, tenant: Tenant, member: Member) -> None:
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=member.id,
            scope_item=SCOPE_PULSE,
            consent_version=CONSENT_VERSION,
        )
    )
    session.commit()


def test_submit_hides_respondent_key_and_dedupes(client: TestClient, session: Session) -> None:
    tenant, _repo, members = _seed(session)
    _grant_pulse(session, tenant, members[1])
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


def test_submit_requires_separate_pulse_consent(client: TestClient, session: Session) -> None:
    tenant, _repo, _members = _seed(session, slug="pulse-consent")
    _login(client, "pulse-consent", 9102, "member1", "member")
    payload = {"satisfaction": 4, "learning": 5, "support": 3}

    # No pulse grant: submission is rejected and nothing is stored.
    denied = client.post("/api/v1/tenants/pulse-consent/pulse/responses", json=payload)
    assert denied.status_code == 403
    assert session.exec(select(PulseResponse)).all() == []
    # Aggregates stay readable without pulse consent (team-level, n>=3 floor).
    assert client.get("/api/v1/tenants/pulse-consent/pulse/aggregate").status_code == 200

    # Explicit opt-in via brief alias "d" enables submission.
    granted = client.post("/api/v1/tenants/pulse-consent/me/consents", json={"scope": "d"})
    assert granted.status_code == 200
    assert granted.json()["scope"] == SCOPE_PULSE
    assert granted.json()["alias"] == "d"
    assert granted.json()["granted"] is True

    allowed = client.post("/api/v1/tenants/pulse-consent/pulse/responses", json=payload)
    assert allowed.status_code == 201
    assert len(session.exec(select(PulseResponse)).all()) == 1
    assert tenant.id == session.exec(select(PulseResponse)).one().tenant_id


def test_withdrawal_deletes_pulse_rows_and_drops_below_floor(
    client: TestClient, session: Session
) -> None:
    tenant, _repo, members = _seed(session, slug="pulse-withdraw-consent")
    _grant_pulse(session, tenant, members[0])
    _grant_pulse(session, tenant, members[1])
    _grant_pulse(session, tenant, members[2])
    week = _current_week_start(tenant)
    for member, answers in zip(members, [(5, 5, 5), (4, 4, 4), (3, 3, 3)], strict=True):
        session.add(
            PulseResponse(
                tenant_id=tenant.id,
                week_start=week,
                respondent_key=respondent_key_for(member.id, week),
                satisfaction=answers[0],
                learning=answers[1],
                support=answers[2],
            )
        )
    session.commit()

    _login(client, "pulse-withdraw-consent", 9102, "member1", "member")
    before = _aggregate(client, "pulse-withdraw-consent", week)
    assert before["respondents"] == 3 and before["suppressed"] is False

    withdrawn = client.post("/api/v1/tenants/pulse-withdraw-consent/me/consents/pulse/withdraw")
    assert withdrawn.status_code == 200
    body = withdrawn.json()
    assert body["scope"] == SCOPE_PULSE
    assert body["changed"] is True
    assert body["pulse_rows_deleted"] == 1

    remaining = session.exec(select(PulseResponse)).all()
    assert len(remaining) == 2
    assert all(row.respondent_key != respondent_key_for(members[1].id, week) for row in remaining)
    after = _aggregate(client, "pulse-withdraw-consent", week)
    assert after["respondents"] is None
    assert after["suppressed"] is True
    assert after["questions"]["satisfaction"]["mean"] is None

    # Withdrawing again is a no-op; re-granting does not backfill pulse rows.
    again = client.post("/api/v1/tenants/pulse-withdraw-consent/me/consents/pulse/withdraw")
    assert again.json()["changed"] is False
    regranted = client.post(
        "/api/v1/tenants/pulse-withdraw-consent/me/consents",
        json={"scope": "pulse"},
    )
    assert regranted.json()["granted"] is True
    assert len(session.exec(select(PulseResponse)).all()) == 2


def test_viewer_cannot_submit(client: TestClient, session: Session) -> None:
    _seed(session, slug="pulse-viewer")
    _login(client, "pulse-viewer", 9103, "member2", "viewer")
    response = client.post(
        "/api/v1/tenants/pulse-viewer/pulse/responses",
        json={"satisfaction": 3, "learning": 3, "support": 3},
    )
    assert response.status_code == 403


def _add_pulse(
    session: Session, tenant: Tenant, week: date, key: str, answers: tuple[int, int, int]
) -> None:
    session.add(
        PulseResponse(
            tenant_id=tenant.id,
            week_start=week,
            respondent_key=key,
            satisfaction=answers[0],
            learning=answers[1],
            support=answers[2],
        )
    )
    session.commit()


def _aggregate(client: TestClient, slug: str, week: date) -> dict[str, Any]:
    response = client.get(
        f"/api/v1/tenants/{slug}/pulse/aggregate",
        params={"week_start": week.isoformat()},
    )
    assert response.status_code == 200
    return response.json()


def test_aggregate_withholds_counts_below_three(client: TestClient, session: Session) -> None:
    """ADR-011: n = 1 and n = 2 must never be disclosed as exact counts."""
    tenant, _repo, _members = _seed(session, slug="pulse-agg")
    week = datetime(2026, 10, 5, tzinfo=UTC).date()
    week = week - timedelta(days=week.weekday())
    _login(client, "pulse-agg", 9101, "owner1", "owner")

    empty = _aggregate(client, "pulse-agg", week)
    assert empty["respondents"] == 0
    assert empty["suppressed"] is True
    assert empty["questions"]["satisfaction"]["mean"] is None

    _add_pulse(session, tenant, week, "key-0", (5, 4, 3))
    one = _aggregate(client, "pulse-agg", week)
    assert one["respondents"] is None
    assert one["suppressed"] is True
    assert one["questions"]["learning"]["mean"] is None

    _add_pulse(session, tenant, week, "key-1", (4, 4, 4))
    two = _aggregate(client, "pulse-agg", week)
    assert two["respondents"] is None
    assert two["suppressed"] is True
    assert two["questions"]["satisfaction"]["mean"] is None
    assert "key-0" not in str(two)

    _add_pulse(session, tenant, week, "key-2", (3, 2, 5))
    measured = _aggregate(client, "pulse-agg", week)
    assert measured["respondents"] == 3
    assert measured["suppressed"] is False
    assert measured["questions"]["satisfaction"]["mean"] == 4.0
    assert measured["questions"]["support"]["mean"] == 4.0


def test_aggregate_drops_below_floor_after_withdrawal(client: TestClient, session: Session) -> None:
    tenant, _repo, _members = _seed(session, slug="pulse-withdraw")
    week = datetime(2026, 10, 12, tzinfo=UTC).date()
    week = week - timedelta(days=week.weekday())
    for index, answers in enumerate([(5, 5, 5), (4, 4, 4), (3, 3, 3)]):
        _add_pulse(session, tenant, week, f"withdraw-key-{index}", answers)

    _login(client, "pulse-withdraw", 9101, "owner1", "owner")
    before = _aggregate(client, "pulse-withdraw", week)
    assert before["respondents"] == 3
    assert before["suppressed"] is False

    # Withdrawal purges the member's pulse rows by recomputed respondent key.
    removed = session.exec(
        select(PulseResponse).where(PulseResponse.respondent_key == "withdraw-key-1")
    ).one()
    session.delete(removed)
    session.commit()

    after = _aggregate(client, "pulse-withdraw", week)
    assert after["respondents"] is None
    assert after["suppressed"] is True
    assert after["questions"]["satisfaction"]["mean"] is None


def test_perception_gap_insufficient_then_measured(client: TestClient, session: Session) -> None:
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
    prs = [_seed_pr(session, tenant, repo, 8001 + i, now - timedelta(days=2), 48) for i in range(5)]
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
    # Author self-reply on their own PR must not inflate reviews_counted or shift HHI (#372).
    own_pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=8099,
        number=8099,
        title="Own PR",
        state="open",
        author_login="carol",
        created_at=now - timedelta(days=2),
        updated_at=now - timedelta(days=1),
    )
    session.add(own_pr)
    session.commit()
    session.refresh(own_pr)
    session.add(
        Review(
            tenant_id=tenant.id,
            pr_id=own_pr.id,
            github_id=69999,
            reviewer_login="carol",
            state="COMMENTED",
            submitted_at=now - timedelta(days=1),
        )
    )
    session.commit()

    measured = client.get("/api/v1/tenants/pulse-gap/pulse/perception-gap")
    body = measured.json()
    assert body["status"] == "measured"
    assert body["reviews_counted"] == 5
    assert body["target_source"] == "agreement"
    assert body["median_cycle_hours"] == 48.0
    assert body["flow_score"] == 0.5
    assert body["hhi"] == 0.52
    assert body["collab_score"] == 0.48
    assert body["composite"] == 0.49
