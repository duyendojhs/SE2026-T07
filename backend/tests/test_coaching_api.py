"""Coaching API: agreements, interventions, and effect windows (#66)."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth.session import SessionData, create_session_token
from app.models import (
    AuditLog,
    Installation,
    Member,
    PullRequest,
    Repository,
    Tenant,
)


def _seed_tenant(session: Session, slug: str = "coaching-test") -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    owner = Member(tenant_id=tenant.id, github_id=9001, login="owner1", role="owner")
    member = Member(tenant_id=tenant.id, github_id=9002, login="member1", role="member")
    session.add_all([owner, member])
    installation = Installation(
        tenant_id=tenant.id, installation_id=777, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=888,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    return tenant, repo


def _login(client: TestClient, slug: str, github_id: int, login: str, role: str) -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login=login, tenant_slug=slug, role=role)
    )
    client.cookies.set("gpc_session", token)


def _seed_merged_pr(
    session: Session,
    tenant: Tenant,
    repo: Repository,
    github_id: int,
    merged_at: datetime,
    cycle_hours: float,
) -> None:
    session.add(
        PullRequest(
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
    )
    session.commit()


def test_agreement_versioning_role_gate_and_audit(client: TestClient, session: Session) -> None:
    _seed_tenant(session)
    payload_v1 = {
        "name": "Review SLA",
        "metric_key": "review_latency_hours",
        "comparator": "<=",
        "target": 24,
        "active_from": "2026-10-01",
    }
    _login(client, "coaching-test", 9002, "member1", "member")
    assert (
        client.post("/api/v1/tenants/coaching-test/agreements", json=payload_v1).status_code == 403
    )

    _login(client, "coaching-test", 9001, "owner1", "owner")
    first = client.post("/api/v1/tenants/coaching-test/agreements", json=payload_v1)
    assert first.status_code == 201

    payload_v2 = dict(payload_v1, target=12, active_from="2026-11-01")
    second = client.post("/api/v1/tenants/coaching-test/agreements", json=payload_v2)
    assert second.status_code == 201

    listed = client.get(
        "/api/v1/tenants/coaching-test/agreements",
        params={"metric_key": "review_latency_hours"},
    )
    assert listed.status_code == 200
    rows = listed.json()
    assert len(rows) == 2
    assert rows[0]["target"] == 12
    assert rows[1]["active_to"] == "2026-10-31"

    audits = session.exec(select(AuditLog).where(AuditLog.action == "agreement.created")).all()
    assert len(audits) == 2


def test_agreements_tenant_isolation(client: TestClient, session: Session) -> None:
    _seed_tenant(session)
    _login(client, "other-tenant", 9001, "owner1", "owner")
    response = client.get("/api/v1/tenants/coaching-test/agreements")
    assert response.status_code == 403


def test_intervention_effect_insufficient_then_measured(
    client: TestClient, session: Session
) -> None:
    tenant, repo = _seed_tenant(session, slug="coaching-effect")
    _login(client, "coaching-effect", 9001, "owner1", "owner")

    created = client.post(
        "/api/v1/tenants/coaching-effect/interventions",
        json={
            "action": "review within 24h",
            "planned_at": "2026-10-22T00:00:00Z",
            "expected_effect": "median cycle time drops",
        },
    )
    assert created.status_code == 201
    intervention_id = created.json()["id"]

    start = datetime(2026, 10, 22, tzinfo=UTC)
    for i in range(2):
        _seed_merged_pr(session, tenant, repo, 7001 + i, start - timedelta(days=12), 48)
        _seed_merged_pr(session, tenant, repo, 7101 + i, start + timedelta(days=5), 24)

    effect = client.get(f"/api/v1/tenants/coaching-effect/interventions/{intervention_id}/effect")
    assert effect.status_code == 200
    body = effect.json()
    assert body["status"] == "insufficient_data"
    assert body["baseline"]["n"] == 2
    assert body["baseline"]["median_cycle_hours"] is None
    assert body["post"]["n"] == 2

    for i in range(2, 5):
        _seed_merged_pr(session, tenant, repo, 7001 + i, start - timedelta(days=12), 48)
        _seed_merged_pr(session, tenant, repo, 7101 + i, start + timedelta(days=5), 24)

    measured = client.get(f"/api/v1/tenants/coaching-effect/interventions/{intervention_id}/effect")
    body = measured.json()
    assert body["status"] == "measured"
    assert body["baseline"]["median_cycle_hours"] == 48.0
    assert body["post"]["median_cycle_hours"] == 24.0
    assert body["delta_median_hours"] == -24.0


def test_agreement_metric_catalog_is_readable_by_every_role(
    client: TestClient, session: Session
) -> None:
    _seed_tenant(session)
    for github_id, login, role in [(9001, "owner1", "owner"), (9002, "member1", "member")]:
        _login(client, "coaching-test", github_id, login, role)
        response = client.get("/api/v1/tenants/coaching-test/agreements/metrics")
        assert response.status_code == 200
        catalog = {item["metric_key"]: item for item in response.json()}
        assert set(catalog) == {
            "target_cycle_hours",
            "review_latency_hours",
            "wip_count",
            "review_concentration_hhi",
        }
        assert catalog["wip_count"]["enforced_by"] == "rule:wip_limit"
        assert catalog["target_cycle_hours"]["enforced_by"] == "pulse:perception_gap"
    _login(client, "coaching-test", 9003, "viewer1", "viewer")
    assert client.get("/api/v1/tenants/coaching-test/agreements/metrics").status_code == 200
    client.cookies.clear()
    assert client.get("/api/v1/tenants/coaching-test/agreements/metrics").status_code == 401


def test_agreement_reports_enforced_by_and_none_for_custom_keys(
    client: TestClient, session: Session
) -> None:
    _seed_tenant(session)
    _login(client, "coaching-test", 9001, "owner1", "owner")
    for key in ("wip_count", "cycle_time_p50"):
        created = client.post(
            "/api/v1/tenants/coaching-test/agreements",
            json={
                "name": key,
                "metric_key": key,
                "comparator": "<=",
                "target": 5,
                "active_from": "2026-01-01T00:00:00Z",
            },
        )
        assert created.status_code == 201, created.text
    listed = {
        a["metric_key"]: a for a in client.get("/api/v1/tenants/coaching-test/agreements").json()
    }
    assert listed["wip_count"]["enforced_by"] == "rule:wip_limit"
    assert listed["cycle_time_p50"]["enforced_by"] is None
