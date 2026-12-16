"""Dashboard and progress endpoints with cache (#146)."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

import app.metrics.cache as cache_module
from app.auth.session import SessionData, create_session_token
from app.metrics.cache import dashboard_key, progress_key
from app.models import (
    Finding,
    Installation,
    Issue,
    Member,
    PullRequest,
    Repository,
    Review,
    Tenant,
)
from app.rules.runner import run_rules_for_tenant

SLUG = "dash-test"


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.gets = 0
        self.sets = 0
        self.deletes = 0

    def get(self, key: str) -> str | None:
        self.gets += 1
        return self.store.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.sets += 1
        self.store[key] = value
        return True

    def delete(self, *keys: str) -> int:
        self.deletes += 1
        removed = 0
        for key in keys:
            if key in self.store:
                del self.store[key]
                removed += 1
        return removed


def _install_fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    fake = FakeRedis()
    monkeypatch.setattr(cache_module, "get_client", lambda: fake)
    return fake


def _login(client: TestClient, slug: str, github_id: int = 7001, role: str = "owner") -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login="session-user", tenant_slug=slug, role=role)
    )
    client.cookies.set("gpc_session", token)


def _seed_tenant(
    session: Session, slug: str, installation_id: int, repo_name: str = "acme/repo"
) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    session.add_all(
        [
            Member(tenant_id=tenant.id, github_id=7001, login="dash-alice", role="owner"),
            Member(tenant_id=tenant.id, github_id=7002, login="dash-bob", role="member"),
        ]
    )
    installation = Installation(
        tenant_id=tenant.id, installation_id=installation_id, account_login="acme"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=installation_id + 1,
        full_name=repo_name,
    )
    session.add(repo)
    session.commit()
    return tenant, repo


def _seed_dashboard_data(
    session: Session, tenant: Tenant, repo: Repository, now: datetime
) -> dict[str, Finding]:
    # Open PR #1 unreviewed -> awaiting review.
    pr1 = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=7101,
        number=1,
        title="Waiting PR",
        state="open",
        author_login="dash-alice",
        created_at=now - timedelta(days=2),
        updated_at=now - timedelta(days=2),
    )
    # Open PR #2 reviewed by dash-alice, plus five more reviews for HHI n=6.
    pr2 = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=7102,
        number=2,
        title="Reviewed PR",
        state="open",
        author_login="dash-bob",
        created_at=now - timedelta(days=2),
        updated_at=now - timedelta(days=1),
    )
    session.add_all([pr1, pr2])
    session.commit()
    # All six reviews belong to PR #2 so PR #1 stays awaiting review.
    for index in range(6):
        session.add(
            Review(
                tenant_id=tenant.id,
                pr_id=pr2.id,
                github_id=7200 + index,
                reviewer_login="dash-alice",
                state="APPROVED",
                submitted_at=now - timedelta(days=1),
            )
        )
    # Merged PRs inside the last week for throughput.
    for offset in range(2):
        session.add(
            PullRequest(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=7300 + offset,
                number=10 + offset,
                title=f"Merged {offset}",
                state="closed",
                author_login="dash-bob",
                created_at=now - timedelta(days=4),
                updated_at=now - timedelta(days=1),
                merged_at=now - timedelta(days=1),
            )
        )
    # Sprint 1: 4 closed / 4 open, all assigned in the last 7 days.
    for index in range(8):
        closed = index < 4
        session.add(
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=7400 + index,
                number=20 + index,
                title=f"Sprint issue {index}",
                state="closed" if closed else "open",
                author_login="dash-alice",
                assignee_logins=["dash-bob"],
                created_at=now - timedelta(days=40),
                updated_at=now - timedelta(days=1),
                closed_at=now - timedelta(days=2) if closed else None,
                milestone_number=1,
                milestone_title="Sprint 1",
                milestone_assigned_at=now - timedelta(days=1),
            )
        )
    session.commit()
    findings = {
        "top": Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="stale_pr",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=90.0,
            status="open",
            title="Stale PR",
            description="Review stale PRs.",
            evidence_json={"pr_number": 1, "stale_pr_count": 4},
            metrics_json={"n": 4, "weak_signal": True},
            dedupe_key="stale_pr@v1:team:top",
            detected_at=now,
        ),
        "ack": Finding(
            tenant_id=tenant.id,
            repo_id=None,
            rule_id="wip_limit",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=80.0,
            status="acknowledged",
            title="WIP limit",
            description="Too much work in progress.",
            evidence_json={},
            metrics_json={"n": 8, "weak_signal": False},
            dedupe_key="wip_limit@v1:team:ack",
            detected_at=now,
        ),
        "third": Finding(
            tenant_id=tenant.id,
            repo_id=None,
            rule_id="review_concentration",
            rule_version=2,
            severity="warning",
            confidence="medium",
            priority_score=70.0,
            status="open",
            title="Concentrated reviews",
            description="Redistribute review load.",
            evidence_json={"review_concentration_hhi": 1.0},
            metrics_json={"n": 6, "weak_signal": False},
            dedupe_key="review_concentration@v2:team:third",
            detected_at=now,
        ),
        "resolved": Finding(
            tenant_id=tenant.id,
            repo_id=repo.id,
            rule_id="stale_pr",
            rule_version=1,
            severity="warning",
            confidence="medium",
            priority_score=100.0,
            status="resolved",
            title="Resolved finding",
            description="Done.",
            evidence_json={},
            metrics_json={"n": 1, "weak_signal": True},
            dedupe_key="stale_pr@v1:team:resolved",
            detected_at=now,
            resolved_at=now,
        ),
    }
    session.add_all(list(findings.values()))
    session.commit()
    return findings


def test_dashboard_reports_kpis_top_findings_and_no_logins(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    now = datetime.now(UTC)
    tenant, repo = _seed_tenant(session, SLUG, 8001)
    findings = _seed_dashboard_data(session, tenant, repo, now)
    _login(client, SLUG)

    response = client.get(f"/api/v1/tenants/{SLUG}/dashboard")
    assert response.status_code == 200
    body = response.json()
    kpis = body["kpis"]
    assert set(kpis) == {
        "prs_awaiting_review",
        "stale_issue_count",
        "milestone_completion",
        "review_concentration_hhi",
    }
    for kpi in kpis.values():
        assert "n" in kpi and "weak_signal" in kpi
    assert kpis["prs_awaiting_review"]["value"] == 1.0
    assert kpis["stale_issue_count"]["value"] == 4.0
    assert kpis["stale_issue_count"]["weak_signal"] is False
    milestone = kpis["milestone_completion"]
    assert milestone["value"] == 50.0
    assert milestone["meta"]["label"] == "4/8 issues"
    assert milestone["meta"]["done"] == 4 and milestone["meta"]["total"] == 8
    assert milestone["meta"]["milestone"] == "Sprint 1"
    assert milestone["weak_signal"] is False
    hhi = kpis["review_concentration_hhi"]
    assert hhi["value"] == 1.0
    assert hhi["n"] == 6 and hhi["weak_signal"] is False
    assert body["has_milestones"] is True
    assert body["milestone_fallback"] is None
    top = body["top_findings"]
    assert [row["id"] for row in top] == [
        str(findings["top"].id),
        str(findings["ack"].id),
        str(findings["third"].id),
    ]
    assert top[0]["evidence_links"] == ["https://github.com/acme/repo/pull/1"]
    assert top[2]["action"] == "Redistribute review load across the team."
    assert top[2]["falsification"] is not None
    # I-04: no login or per-person field anywhere in the dashboard payload.
    serialized = json.dumps(body)
    assert "dash-alice" not in serialized
    assert "dash-bob" not in serialized
    keys: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                keys.add(str(key).lower())
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(body)
    for forbidden_key in (
        "login",
        "author_login",
        "reviewer_login",
        "assignee_logins",
        "rank",
        "ranking",
    ):
        assert forbidden_key not in keys


def test_progress_reports_four_week_series_milestones_and_scope_change(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    now = datetime.now(UTC)
    tenant, repo = _seed_tenant(session, SLUG, 8001)
    _seed_dashboard_data(session, tenant, repo, now)
    _login(client, SLUG)

    response = client.get(f"/api/v1/tenants/{SLUG}/progress")
    assert response.status_code == 200
    body = response.json()
    assert body["weeks"] == 4
    series = body["series"]
    assert len(series) == 4
    assert set(series[0]) == {
        "week_start",
        "week_end",
        "issues_opened",
        "issues_closed",
        "prs_merged",
    }
    assert series[-1]["issues_closed"] == 4
    assert series[-1]["prs_merged"] == 2
    assert body["has_milestones"] is True
    assert [item["meta"]["milestone"] for item in body["milestones"]] == ["Sprint 1"]
    assert body["milestones"][0]["meta"]["label"] == "4/8 issues"
    assert body["throughput_fallback"] is None
    scope = body["scope_change"]
    assert scope["meta"]["status"] == "known"
    assert scope["value"] == 8.0
    assert "dash-alice" not in json.dumps(body)


def test_no_milestones_falls_back_to_throughput_with_reason(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    now = datetime.now(UTC)
    tenant, repo = _seed_tenant(session, "dash-none", 8101, "acme/none")
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=7501,
            number=1,
            title="No milestone issue",
            state="open",
            created_at=now - timedelta(days=2),
            updated_at=now - timedelta(days=2),
        )
    )
    session.add(
        PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=7502,
            number=2,
            title="Merged",
            state="closed",
            created_at=now - timedelta(days=3),
            updated_at=now - timedelta(days=1),
            merged_at=now - timedelta(days=1),
        )
    )
    session.commit()
    _login(client, "dash-none")

    dashboard = client.get("/api/v1/tenants/dash-none/dashboard").json()
    assert dashboard["has_milestones"] is False
    kpi = dashboard["kpis"]["milestone_completion"]
    assert kpi["value"] is None
    assert kpi["meta"]["hidden"] is True
    assert kpi["meta"]["label"] == "0/0 issues"
    fallback = dashboard["milestone_fallback"]
    assert fallback["metric"]["key"] == "throughput_per_week"
    assert fallback["metric"]["value"] == 1.0
    assert "No milestones" in fallback["reason"]

    progress = client.get("/api/v1/tenants/dash-none/progress").json()
    assert progress["has_milestones"] is False
    assert progress["milestones"] == []
    assert progress["throughput_fallback"]["metric"]["key"] == "throughput_per_week"
    assert "No milestones" in progress["throughput_fallback"]["reason"]
    assert progress["scope_change"]["value"] is None
    assert progress["scope_change"]["meta"]["status"] == "unknown"


def test_dashboard_cache_hit_and_invalidation(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _install_fake_redis(monkeypatch)
    now = datetime.now(UTC)
    tenant, repo = _seed_tenant(session, SLUG, 8001)
    findings = _seed_dashboard_data(session, tenant, repo, now)
    _login(client, SLUG)
    dkey = dashboard_key(tenant.id)
    pkey = progress_key(tenant.id)

    first = client.get(f"/api/v1/tenants/{SLUG}/dashboard").json()
    assert dkey in fake.store and fake.sets == 1
    assert first["kpis"]["prs_awaiting_review"]["value"] == 1.0
    # Second call is a cache hit.
    second = client.get(f"/api/v1/tenants/{SLUG}/dashboard").json()
    assert second == first
    assert fake.gets == 2 and fake.sets == 1

    # Data changes behind the cache do not leak until invalidation.
    session.add(
        PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=7199,
            number=99,
            title="Fresh unreviewed",
            state="open",
            author_login="dash-bob",
            created_at=now - timedelta(hours=1),
            updated_at=now - timedelta(hours=1),
        )
    )
    session.commit()
    stale = client.get(f"/api/v1/tenants/{SLUG}/dashboard").json()
    assert stale["kpis"]["prs_awaiting_review"]["value"] == 1.0

    # Acknowledging a finding invalidates the cache; next call is fresh.
    ack = client.post(
        f"/api/v1/tenants/{SLUG}/findings/{findings['top'].id}/acknowledge"
    )
    assert ack.status_code == 200
    assert dkey not in fake.store and pkey not in fake.store
    fresh = client.get(f"/api/v1/tenants/{SLUG}/dashboard").json()
    assert fresh["kpis"]["prs_awaiting_review"]["value"] == 2.0
    assert fresh["top_findings"][0]["status"] == "acknowledged"
    assert fake.sets == 2

    # Progress is cached too and dropped by rule runs / consent changes.
    client.get(f"/api/v1/tenants/{SLUG}/progress")
    assert pkey in fake.store
    fake.gets = 0
    cached_progress = client.get(f"/api/v1/tenants/{SLUG}/progress").json()
    assert fake.gets == 1 and cached_progress["weeks"] == 4
    run_rules_for_tenant(session, tenant.id, as_of=now)
    session.commit()
    assert dkey not in fake.store and pkey not in fake.store

    fresh = client.get(f"/api/v1/tenants/{SLUG}/dashboard").json()
    assert fresh["kpis"]["prs_awaiting_review"]["value"] == 2.0
    client.post(f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "b"})
    assert dkey not in fake.store and pkey not in fake.store


def test_redis_unreachable_is_a_cache_miss(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreachable() -> Any:
        raise RuntimeError("redis down")

    monkeypatch.setattr(cache_module, "get_client", unreachable)
    now = datetime.now(UTC)
    tenant, repo = _seed_tenant(session, SLUG, 8001)
    _seed_dashboard_data(session, tenant, repo, now)
    _login(client, SLUG)

    dashboard = client.get(f"/api/v1/tenants/{SLUG}/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.json()["kpis"]["prs_awaiting_review"]["value"] == 1.0
    progress = client.get(f"/api/v1/tenants/{SLUG}/progress")
    assert progress.status_code == 200
    assert len(progress.json()["series"]) == 4


def test_other_tenant_gets_403(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    _seed_tenant(session, SLUG, 8001)
    _seed_tenant(session, "dash-other", 8201)
    _login(client, SLUG)
    assert client.get("/api/v1/tenants/dash-other/dashboard").status_code == 403
    assert client.get("/api/v1/tenants/dash-other/progress").status_code == 403
    assert client.get("/api/v1/tenants/dash-other/dashboard?as_of=2026-12-10T12:00:00Z").status_code == 403


def test_warm_dashboard_latency_p95_under_1_5s_on_seeded_dataset(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    now = datetime.now(UTC)
    tenant, repo = _seed_tenant(session, "dash-perf", 8301, "acme/perf")
    for index in range(40):
        pr = PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=9000 + index,
            number=index + 1,
            title=f"PR {index}",
            state="open" if index % 2 == 0 else "closed",
            author_login="dash-alice",
            created_at=now - timedelta(days=10),
            updated_at=now - timedelta(days=1),
            merged_at=now - timedelta(days=1) if index % 2 else None,
        )
        session.add(pr)
    for index in range(60):
        session.add(
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=9500 + index,
                number=index + 1,
                title=f"Issue {index}",
                state="closed" if index % 3 == 0 else "open",
                created_at=now - timedelta(days=20),
                updated_at=now - timedelta(days=2),
                closed_at=now - timedelta(days=2) if index % 3 == 0 else None,
                milestone_title="Sprint X" if index < 30 else None,
                milestone_assigned_at=now - timedelta(days=1) if index < 30 else None,
            )
        )
    session.commit()
    _login(client, "dash-perf")
    timings: list[float] = []
    for index in range(20):
        if index % 5 == 0:
            cache_module.invalidate_dashboard_cache(tenant.id)
        start = time.perf_counter()
        response = client.get("/api/v1/tenants/dash-perf/dashboard")
        timings.append(time.perf_counter() - start)
        assert response.status_code == 200
    timings.sort()
    p95 = timings[int(0.95 * (len(timings) - 1))]
    assert p95 <= 1.5, f"warm dashboard p95={p95:.3f}s timings={timings}"
