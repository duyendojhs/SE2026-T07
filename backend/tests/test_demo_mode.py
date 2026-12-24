"""Tests for Wave P4b offline dual-mode sandbox (DEMO_MODE)."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from app.api import auth as auth_api
from app.audit.service import AuditService
from app.db import get_session
from app.demo.seed import DEMO_REPO_FULL_NAME, DEMO_TENANT_SLUG, seed_demo_workspace
from app.main import app
from app.models import (
    Agreement,
    AuditLog,
    Intervention,
    Issue,
    Member,
    PullRequest,
    PulseResponse,
    Repository,
    Tenant,
)


@pytest.fixture
def demo_db(tmp_path) -> Generator[Session, None, None]:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'demo.db'}",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def client(demo_db: Session) -> Generator[TestClient, None, None]:
    def override_session() -> Generator[Session, None, None]:
        yield demo_db

    app.dependency_overrides[get_session] = override_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_auth_mode_reflects_setting(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth_api.settings, "demo_mode", False)
    assert client.get("/api/v1/auth/mode").json() == {"demo_mode": False}

    monkeypatch.setattr(auth_api.settings, "demo_mode", True)
    assert client.get("/api/v1/auth/mode").json() == {"demo_mode": True}


def test_demo_login_returns_404_when_disabled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth_api.settings, "demo_mode", False)
    response = client.post("/api/v1/auth/demo")
    assert response.status_code == 404


def test_seed_demo_workspace_is_idempotent_and_audit_chain_valid(demo_db: Session) -> None:
    tenant_1, owner_1 = seed_demo_workspace(demo_db)
    counts_first = {
        "tenants": len(demo_db.exec(select(Tenant)).all()),
        "repos": len(demo_db.exec(select(Repository)).all()),
        "members": len(demo_db.exec(select(Member)).all()),
        "issues": len(demo_db.exec(select(Issue)).all()),
        "prs": len(demo_db.exec(select(PullRequest)).all()),
        "agreements": len(demo_db.exec(select(Agreement)).all()),
        "interventions": len(demo_db.exec(select(Intervention)).all()),
        "pulse": len(demo_db.exec(select(PulseResponse)).all()),
        "audit": len(demo_db.exec(select(AuditLog)).all()),
    }

    tenant_2, owner_2 = seed_demo_workspace(demo_db)
    assert tenant_2.id == tenant_1.id
    assert owner_2.id == owner_1.id
    assert counts_first == {
        "tenants": len(demo_db.exec(select(Tenant)).all()),
        "repos": len(demo_db.exec(select(Repository)).all()),
        "members": len(demo_db.exec(select(Member)).all()),
        "issues": len(demo_db.exec(select(Issue)).all()),
        "prs": len(demo_db.exec(select(PullRequest)).all()),
        "agreements": len(demo_db.exec(select(Agreement)).all()),
        "interventions": len(demo_db.exec(select(Intervention)).all()),
        "pulse": len(demo_db.exec(select(PulseResponse)).all()),
        "audit": len(demo_db.exec(select(AuditLog)).all()),
    }

    verify = AuditService().verify(demo_db, tenant_id=tenant_1.id)
    assert verify["valid"] is True
    assert verify["checked_entries"] >= 2


def test_demo_login_sets_session_and_core_endpoints_return_200(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth_api.settings, "demo_mode", True)

    login = client.post("/api/v1/auth/demo")
    assert login.status_code == 200
    assert login.json() == {
        "tenant_slug": DEMO_TENANT_SLUG,
        "role": "owner",
        "demo_mode": True,
    }

    me = client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["tenant_slug"] == DEMO_TENANT_SLUG
    assert me.json()["role"] == "owner"
    assert me.json()["demo_mode"] is True

    repos = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/repos")
    assert repos.status_code == 200
    assert repos.json()[0]["full_name"] == DEMO_REPO_FULL_NAME
    assert repos.json()[0]["sync_status"] == "ready"

    dashboard = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/dashboard")
    assert dashboard.status_code == 200

    progress = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/progress")
    assert progress.status_code == 200
    forecasts = progress.json()["milestone_forecasts"]
    assert len(forecasts) >= 1
    assert any(item["status"] == "ok" for item in forecasts)

    findings = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/findings")
    assert findings.status_code == 200
    assert len(findings.json()) >= 1

    contrib = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/contribution-map")
    assert contrib.status_code == 200
    assert len(contrib.json()["members"]) == 4
    assert contrib.json()["commits_reliable"] is True

    graph = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/collaboration-graph")
    assert graph.status_code == 200
    assert len(graph.json()["nodes"]) >= 4

    summary = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/weekly-summary")
    assert summary.status_code == 200

    agreements = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/agreements")
    assert agreements.status_code == 200
    assert len(agreements.json()) == 1

    interventions = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/interventions")
    assert interventions.status_code == 200
    intervention_id = interventions.json()[0]["id"]
    effect = client.get(
        f"/api/v1/tenants/{DEMO_TENANT_SLUG}/interventions/{intervention_id}/effect"
    )
    assert effect.status_code == 200
    assert effect.json()["status"] == "measured"

    pulse = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/pulse/aggregate")
    assert pulse.status_code == 200
    assert pulse.json()["respondents"] == 4
    assert pulse.json()["suppressed"] is False

    gap = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/pulse/perception-gap")
    assert gap.status_code == 200
    assert gap.json()["status"] == "measured"

    audit = client.get(f"/api/v1/tenants/{DEMO_TENANT_SLUG}/audit/verify")
    assert audit.status_code == 200
    assert audit.json()["valid"] is True
