"""Dashboard and progress endpoints with cache (#146)."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import app.metrics.cache as cache_module
from app.auth.session import SessionData, create_session_token
from app.ingestion.processor import process_raw_event
from app.metrics.cache import dashboard_key, progress_key
from app.models import (
    Finding,
    Installation,
    Issue,
    Member,
    PullRequest,
    RawEvent,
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
        "first_review_median_hours",
        "first_review_n",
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
    ack = client.post(f"/api/v1/tenants/{SLUG}/findings/{findings['top'].id}/acknowledge")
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
    assert (
        client.get("/api/v1/tenants/dash-other/dashboard?as_of=2026-12-10T12:00:00Z").status_code
        == 403
    )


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


@pytest.mark.parametrize("omit_closed_at", [False, True])
def test_progress_historical_closure_counts_characterize_current_row_projection(
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    omit_closed_at: bool,
) -> None:
    """Characterize the current Progress API limitation for reopened issues (#78, R-1).

    This endpoint buckets each issue by its currently stored ``Issue.closed_at``
    rather than an immutable closure-event history. Reopening clears
    ``closed_at`` (both when ``closed_at`` is explicit ``null`` and when it is
    omitted), so an earlier historical ``as_of`` window no longer reports the
    superseded closure, and closing again counts only the latest recorded date.
    """
    _install_fake_redis(monkeypatch)
    tenant, repo = _seed_tenant(session, SLUG, 8001)
    _login(client, SLUG)
    url = f"/api/v1/tenants/{SLUG}/progress"

    def closed_series(as_of: str) -> list[int]:
        response = client.get(url, params={"as_of": as_of})
        assert response.status_code == 200
        return [int(row["issues_closed"]) for row in response.json()["series"]]

    historical_as_of = "2026-11-12T12:00:00.123456+00:00"
    later_as_of = "2026-12-10T12:00:00.123456+00:00"
    events = [
        ("closed", "2026-11-09T10:00:00Z", "closed"),
        ("reopened", "2026-11-19T10:00:00Z", "open"),
        ("closed", "2026-11-24T10:00:00Z", "closed"),
    ]

    for index, (action, timestamp, state) in enumerate(events):
        issue_payload: dict[str, Any] = {
            "id": 101,
            "number": 1,
            "title": "Reopened issue",
            "created_at": "2026-11-01T00:00:00Z",
            "updated_at": timestamp,
            "state": state,
            "closed_at": None if action == "reopened" else timestamp,
        }
        if omit_closed_at and action == "reopened":
            del issue_payload["closed_at"]
        payload = {"action": action, "issue": issue_payload}
        event = RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            event_type="issues",
            delivery_id=f"r1-char-{omit_closed_at}-{index}",
            payload_json=payload,
            payload_hash=hashlib.sha256(
                json.dumps(payload, sort_keys=True).encode("utf-8")
            ).hexdigest(),
        )
        assert process_raw_event(session, event) == "issue_upserted"
        session.commit()

        row = session.exec(select(Issue).where(Issue.tenant_id == tenant.id)).one()
        historical_counts = closed_series(historical_as_of)
        later_counts = closed_series(later_as_of)
        if index == 0:
            assert row.closed_at == datetime(2026, 11, 9, 10, 0, 0)
            assert historical_counts == [0, 0, 0, 1]
            assert later_counts == [0, 0, 0, 0]
        elif index == 1:
            assert row.closed_at is None
            assert historical_counts == [0, 0, 0, 0]
            assert later_counts == [0, 0, 0, 0]
        else:
            assert row.closed_at == datetime(2026, 11, 24, 10, 0, 0)
            assert historical_counts == [0, 0, 0, 0]
            assert later_counts == [0, 1, 0, 0]


def _seed_milestone(
    session: Session,
    tenant: Tenant,
    repo: Repository,
    now: datetime,
    *,
    title: str,
    created_days_ago: int,
    closed_weeks_ago: list[int],
    open_count: int,
    base_id: int,
) -> None:
    index = 0
    for weeks_ago in closed_weeks_ago:
        index += 1
        session.add(
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=base_id + index,
                number=base_id + index,
                title=f"closed {index}",
                state="closed",
                created_at=now - timedelta(days=created_days_ago),
                updated_at=now - timedelta(days=weeks_ago * 7 + 1),
                closed_at=now - timedelta(days=weeks_ago * 7 + 1),
                milestone_title=title,
            )
        )
    for _ in range(open_count):
        index += 1
        session.add(
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=base_id + index,
                number=base_id + index,
                title=f"open {index}",
                state="open",
                created_at=now - timedelta(days=created_days_ago),
                updated_at=now - timedelta(days=1),
                milestone_title=title,
            )
        )
    session.commit()


def test_progress_milestone_forecasts_cover_ok_weak_signal_and_complete(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    now = datetime.now(UTC)
    tenant, repo = _seed_tenant(session, "dash-fc", 8201, "acme/fc")
    # 8 weeks of history: 2 closes in each of the last 7 weeks, 3 still open.
    _seed_milestone(
        session, tenant, repo, now, title="Sprint Ok", created_days_ago=70,
        closed_weeks_ago=[w for w in range(7) for _ in range(2)], open_count=3, base_id=100,
    )  # fmt: skip
    _seed_milestone(
        session, tenant, repo, now, title="Sprint Weak", created_days_ago=10,
        closed_weeks_ago=[0, 0], open_count=4, base_id=200,
    )  # fmt: skip
    _seed_milestone(
        session, tenant, repo, now, title="Sprint Done", created_days_ago=70,
        closed_weeks_ago=[0, 1, 2], open_count=0, base_id=300,
    )  # fmt: skip
    _login(client, "dash-fc")

    body = client.get("/api/v1/tenants/dash-fc/progress").json()

    by_title = {item["milestone"]: item for item in body["milestone_forecasts"]}
    assert set(by_title) == {"Sprint Ok", "Sprint Weak", "Sprint Done"}
    ok = by_title["Sprint Ok"]
    assert ok["status"] == "ok"
    assert ok["remaining"] == 3
    assert ok["weeks_of_data"] == 8
    assert ok["median_weekly_closes"] == 2.0
    assert ok["p50_weeks"] == 2.0
    assert ok["p80_weeks"] is not None and ok["p80_weeks"] >= ok["p50_weeks"]
    assert ok["prob_finish_by_deadline"] is None
    weak = by_title["Sprint Weak"]
    assert weak["status"] == "weak_signal"
    assert weak["remaining"] == 4
    assert weak["weeks_of_data"] == 2
    assert weak["p50_weeks"] is None
    done = by_title["Sprint Done"]
    assert done["status"] == "complete"
    assert done["remaining"] == 0
    assert done["p50_weeks"] == 0.0
    assert "milestones" in body and "series" in body


def test_progress_milestone_forecasts_empty_without_milestones(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    _seed_tenant(session, "dash-fc0", 8301, "acme/fc0")
    _login(client, "dash-fc0")

    body = client.get("/api/v1/tenants/dash-fc0/progress").json()

    assert body["milestone_forecasts"] == []


def test_progress_disambiguates_same_milestone_title_across_repositories(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    now = datetime.now(UTC)
    tenant, repo_a = _seed_tenant(session, "dash-multi-ms", 8401, "acme/backend")
    installation = session.exec(
        select(Installation).where(Installation.tenant_id == tenant.id)
    ).one()
    repo_b = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=8499,
        full_name="acme/frontend",
    )
    session.add(repo_b)
    session.commit()

    # Backend Sprint 1: 100% done; Frontend Sprint 1: 0% done.
    _seed_milestone(
        session, tenant, repo_a, now, title="Sprint 1", created_days_ago=30,
        closed_weeks_ago=[0, 1], open_count=0, base_id=400,
    )  # fmt: skip
    _seed_milestone(
        session, tenant, repo_b, now, title="Sprint 1", created_days_ago=30,
        closed_weeks_ago=[], open_count=2, base_id=500,
    )  # fmt: skip
    _login(client, "dash-multi-ms")

    body = client.get("/api/v1/tenants/dash-multi-ms/progress").json()

    milestones = {m["meta"]["milestone"]: m for m in body["milestones"]}
    assert set(milestones) == {"acme/backend: Sprint 1", "acme/frontend: Sprint 1"}
    assert milestones["acme/backend: Sprint 1"]["value"] == 100.0
    assert milestones["acme/frontend: Sprint 1"]["value"] == 0.0

    forecasts = {f["milestone"]: f for f in body["milestone_forecasts"]}
    assert forecasts["acme/backend: Sprint 1"]["status"] == "complete"
    assert forecasts["acme/frontend: Sprint 1"]["remaining"] == 2

    burnups = {b["milestone"]: b for b in body["burnup"]}
    assert burnups["acme/backend: Sprint 1"]["points"][-1]["completed"] == 2
    assert burnups["acme/frontend: Sprint 1"]["points"][-1]["completed"] == 0


def test_progress_forecast_deadline_uses_team_timezone(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import date

    _install_fake_redis(monkeypatch)
    # 2026-12-10T18:00:00Z is 2026-12-11 01:00 in Asia/Ho_Chi_Minh: local due date
    # 2026-12-10 has already ended, even though 23:59:59 UTC has not yet passed.
    as_of = datetime(2026, 12, 10, 18, 0, tzinfo=UTC)
    tenant, repo = _seed_tenant(session, "dash-tz-fc", 8501, "acme/tz")
    tenant.timezone = "Asia/Ho_Chi_Minh"
    session.add(tenant)
    session.commit()

    due = date(2026, 12, 10)
    for w in range(7):
        session.add(
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=8600 + w,
                number=8600 + w,
                title=f"closed {w}",
                state="closed",
                created_at=as_of - timedelta(days=70),
                updated_at=as_of - timedelta(days=w * 7 + 1),
                closed_at=as_of - timedelta(days=w * 7 + 1),
                milestone_title="Sprint TZ",
                milestone_due_on=due,
            )
        )
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=8699,
            number=8699,
            title="still open",
            state="open",
            created_at=as_of - timedelta(days=70),
            updated_at=as_of - timedelta(days=1),
            milestone_title="Sprint TZ",
            milestone_due_on=due,
        )
    )
    session.commit()
    _login(client, "dash-tz-fc")

    body = client.get(
        "/api/v1/tenants/dash-tz-fc/progress", params={"as_of": as_of.isoformat()}
    ).json()

    assert body["burnup"][0]["time_elapsed_percent"] == 100.0
    assert body["milestone_forecasts"][0]["prob_finish_by_deadline"] == 0.0
