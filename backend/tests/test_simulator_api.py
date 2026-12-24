from app.auth.session import SessionData, create_session_token
from app.core.config import settings
from app.models import Repository, Tenant


def _tenant_and_repo(session, *, slug: str = "alpha") -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    session.refresh(tenant)
    repo = Repository(tenant_id=tenant.id, github_id=100, full_name=f"{slug}/repo")
    session.add(repo)
    session.commit()
    session.refresh(repo)
    return tenant, repo


def _auth(client, slug: str, role: str = "member") -> None:
    token = create_session_token(
        SessionData(github_id=1, login="tester", tenant_slug=slug, role=role)
    )
    client.cookies.set(settings.session_cookie_name, token)


def test_simulator_requires_authentication(client) -> None:
    response = client.post("/api/v1/tenants/alpha/simulator/scenario-runs", json={})
    assert response.status_code == 401


def test_historical_mode_fails_closed(client, session) -> None:
    _, repo = _tenant_and_repo(session)
    _auth(client, "alpha")
    response = client.post(
        "/api/v1/tenants/alpha/simulator/scenario-runs",
        json={
            "repository_id": str(repo.id),
            "calibration_mode": "historical",
            "seed": 1,
            "replications": 10,
            "weeks": 4,
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "unavailable"
    assert response.json()["reason"] == "chronology_not_approved"


def test_cross_tenant_repository_is_not_enumerable(client, session) -> None:
    _tenant_and_repo(session, slug="alpha")
    _, other_repo = _tenant_and_repo(session, slug="beta")
    _auth(client, "alpha")
    response = client.post(
        "/api/v1/tenants/alpha/simulator/scenario-runs",
        json={
            "repository_id": str(other_repo.id),
            "seed": 1,
            "replications": 10,
            "weeks": 4,
        },
    )
    assert response.status_code == 404


def test_synthetic_api_is_aggregate_only(client, session) -> None:
    _, repo = _tenant_and_repo(session)
    _auth(client, "alpha")
    response = client.post(
        "/api/v1/tenants/alpha/simulator/scenario-runs",
        json={
            "repository_id": str(repo.id),
            "seed": 2,
            "replications": 10,
            "weeks": 4,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "available"
    serialized = str(body).lower()
    assert "tenant_id" not in serialized and "repository_id" not in serialized
    assert "reviewer_login" not in serialized and "pr_number" not in serialized


def test_unknown_request_fields_are_rejected(client, session) -> None:
    _, repo = _tenant_and_repo(session)
    _auth(client, "alpha")
    response = client.post(
        "/api/v1/tenants/alpha/simulator/scenario-runs",
        json={
            "repository_id": str(repo.id),
            "seed": 1,
            "replications": 10,
            "weeks": 4,
            "private_trace": True,
        },
    )
    assert response.status_code == 422


def test_viewer_cannot_run_simulation(client, session) -> None:
    _, repo = _tenant_and_repo(session)
    _auth(client, "alpha", role="viewer")
    response = client.post(
        "/api/v1/tenants/alpha/simulator/scenario-runs",
        json={
            "repository_id": str(repo.id),
            "seed": 1,
            "replications": 10,
            "weeks": 4,
        },
    )
    assert response.status_code == 403
