"""`GET /dashboard?weeks=` analytics, review-time target and cache per window (#318)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, select
from test_dashboard_progress_api import (
    _install_fake_redis,
    _login,
    _seed_dashboard_data,
    _seed_tenant,
)

from app.metrics.cache import dashboard_key, invalidate_dashboard_cache
from app.models import Agreement, Finding, PullRequest, Repository, Review, Tenant

SLUG = "dash-window"
URL = f"/api/v1/tenants/{SLUG}/dashboard"
PRESENT_FIELDS = {"as_of", "kpis", "has_milestones", "milestone_fallback", "top_findings"}


def _setup(client: TestClient, session: Session, slug: str = SLUG) -> Tenant:
    tenant, repo = _seed_tenant(session, slug, 8601)
    _seed_dashboard_data(session, tenant, repo, datetime.now(UTC))
    _login(client, slug)
    return tenant


def _today(zone: str = "Asia/Ho_Chi_Minh") -> date:
    return datetime.now(UTC).astimezone(ZoneInfo(zone)).date()


def _agreement(tenant: Tenant, **changes: Any) -> Agreement:
    values: dict[str, Any] = {
        "tenant_id": tenant.id,
        "name": "Review SLA",
        "metric_key": "review_latency_hours",
        "comparator": "<=",
        "target": 24.0,
        "active_from": _today() - timedelta(days=30),
    }
    return Agreement(**{**values, **changes})


def _target(client: TestClient, tenant: Tenant) -> float | None:
    invalidate_dashboard_cache(tenant.id)
    return client.get(URL).json()["analytics"]["first_review_target_hours"]


def test_window_parameter_adds_analytics_and_keeps_present_fields(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    _setup(client, session)

    default = client.get(URL).json()

    assert set(default) == PRESENT_FIELDS | {"analytics"}
    assert default["analytics"]["weeks"] == 8
    assert default["analytics"]["window_end"] == default["as_of"]
    # Seed: two merged pull requests and four closed issues in the last week,
    # eight issues opened 40 days ago.
    assert default["analytics"]["totals"] == {
        "prs_merged": 2,
        "issues_opened": 8,
        "issues_closed": 4,
    }
    assert default["analytics"]["first_review_target_hours"] is None
    for weeks, opened in ((4, 0), (8, 8), (22, 8)):
        payload = client.get(URL, params={"weeks": weeks}).json()
        assert payload["analytics"]["weeks"] == weeks
        assert len(payload["analytics"]["weekly"]) == weeks
        assert payload["analytics"]["totals"]["issues_opened"] == opened
        assert payload["kpis"]["prs_awaiting_review"]["value"] == 1.0
    for bad in ("0", "5", "-4", "52", "abc", ""):
        assert client.get(URL, params={"weeks": bad}).status_code == 422, bad


def test_as_of_moves_the_window(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _install_fake_redis(monkeypatch)
    _setup(client, session)

    analytics = client.get(URL, params={"weeks": 4, "as_of": "2020-02-01T07:00:00+07:00"}).json()[
        "analytics"
    ]

    assert analytics["window_end"] == "2020-02-01T00:00:00+00:00"
    assert analytics["window_start"] == "2020-01-04T00:00:00+00:00"
    assert analytics["totals"] == {"prs_merged": 0, "issues_opened": 0, "issues_closed": 0}
    assert fake.store == {}


def test_review_time_target_follows_the_active_agreement(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    tenant = _setup(client, session)
    other, _ = _seed_tenant(session, "dash-window-other", 8701, "acme/other")
    today = _today()
    ignored = [
        _agreement(other, target=1.0),
        _agreement(tenant, target=2.0, comparator=">="),
        _agreement(tenant, target=3.0, comparator="="),
        _agreement(tenant, target=4.0, active_to=today - timedelta(days=1)),
        _agreement(tenant, target=5.0, active_from=today + timedelta(days=1)),
        _agreement(tenant, target=6.0, metric_key="target_cycle_hours"),
    ]
    session.add_all(ignored)
    session.commit()
    assert _target(client, tenant) is None

    older = _agreement(tenant, target=48.0, active_to=today)
    session.add(older)
    session.commit()
    assert _target(client, tenant) == 48.0

    newer = _agreement(tenant, target=12.0, comparator="<", active_from=today)
    session.add(newer)
    session.commit()
    assert _target(client, tenant) == 12.0


@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Etc/GMT+12"])
def test_target_date_is_the_date_in_the_team_time_zone(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch, zone: str
) -> None:
    _install_fake_redis(monkeypatch)
    tenant = _setup(client, session)
    tenant.timezone = zone
    session.add(tenant)
    # The two zones are 26 hours apart, so their dates always differ.
    session.add(_agreement(tenant, active_from=_today(zone), active_to=_today(zone)))
    session.commit()

    assert _target(client, tenant) == 24.0


def test_cache_is_separate_per_window_and_cleared_together(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _install_fake_redis(monkeypatch)
    tenant = _setup(client, session)
    # A value cached before this change has no analytics and must not be served.
    fake.store[f"gpc:dashboard:{tenant.id}"] = '{"as_of": "old"}'

    first = {weeks: client.get(URL, params={"weeks": weeks}).json() for weeks in (4, 8, 22)}

    assert first[8]["analytics"]["weeks"] == 8
    for weeks in (4, 8, 22):
        assert dashboard_key(tenant.id, weeks) in fake.store
        assert client.get(URL, params={"weeks": weeks}).json() == first[weeks]
    assert fake.sets == 3

    invalidate_dashboard_cache(tenant.id)

    assert [key for key in fake.store if ":v2:" in key] == []


def test_new_agreement_shows_at_once(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    _setup(client, session)
    assert client.get(URL).json()["analytics"]["first_review_target_hours"] is None

    created = client.post(
        f"/api/v1/tenants/{SLUG}/agreements",
        json={
            "name": "Review SLA",
            "metric_key": "review_latency_hours",
            "comparator": "<=",
            "target": 24,
            "active_from": _today().isoformat(),
        },
    )

    assert created.status_code == 201
    assert client.get(URL).json()["analytics"]["first_review_target_hours"] == 24.0


def test_query_count_does_not_grow_with_weeks_or_pull_requests(
    client: TestClient, session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    tenant = _setup(client, session)
    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *args: statements.append(args[2]))

    def queries(weeks: int) -> int:
        invalidate_dashboard_cache(tenant.id)
        statements.clear()
        assert client.get(URL, params={"weeks": weeks}).status_code == 200
        return len(statements)

    before = queries(4)
    now = datetime.now(UTC)
    repo = session.exec(select(Repository).where(Repository.tenant_id == tenant.id)).one()
    for index in range(30):
        pr = PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=8800 + index,
            number=100 + index,
            title=f"Reviewed {index}",
            state="closed",
            author_login="dash-bob",
            created_at=now - timedelta(days=index + 2),
            updated_at=now,
            merged_at=now - timedelta(days=1),
        )
        session.add(pr)
        session.flush()
        session.add(
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=8900 + index,
                reviewer_login="dash-alice",
                state="APPROVED",
                submitted_at=now - timedelta(days=index + 1),
            )
        )
    session.commit()

    assert queries(22) == before


def _finding(tenant: Tenant, key: str, rule: str, severity: str, **changes: Any) -> Finding:
    values: dict[str, Any] = {
        "tenant_id": tenant.id,
        "rule_id": rule,
        "rule_version": 1,
        "severity": severity,
        "confidence": "medium",
        "priority_score": 50.0,
        "status": "open",
        "title": rule,
        "description": rule,
        "dedupe_key": f"{rule}:{key}",
        "detected_at": datetime.now(UTC),
    }
    return Finding(**{**values, **changes})


def test_findings_are_counted_per_rule_with_the_highest_severity(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    tenant = _setup(client, session)
    other, _ = _seed_tenant(session, "dash-window-other", 8701, "acme/other")
    # The seed has stale_pr, wip_limit (acknowledged), review_concentration and
    # one resolved finding, each "warning".
    session.add_all(
        [
            _finding(tenant, "a", "wip_limit", "high"),
            _finding(tenant, "b", "wip_limit", "info"),
            _finding(tenant, "c", "stale_pr", "low", status="acknowledged"),
            _finding(tenant, "d", "stale_pr", "critical", status="resolved"),
            _finding(tenant, "e", "stale_pr", "critical", deleted_at=datetime.now(UTC)),
            _finding(other, "f", "stale_pr", "critical"),
            _finding(tenant, "g", "large_pr", "medium"),
        ]
    )
    session.commit()

    analytics = client.get(URL).json()["analytics"]

    assert analytics["findings_by_rule"] == [
        {"rule_id": "wip_limit", "severity": "high", "count": 3},
        {"rule_id": "stale_pr", "severity": "warning", "count": 2},
        {"rule_id": "large_pr", "severity": "medium", "count": 1},
        {"rule_id": "review_concentration", "severity": "warning", "count": 1},
    ]


def test_flow_block_reads_stored_sizes_and_matches_the_stale_count(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _install_fake_redis(monkeypatch)
    tenant = _setup(client, session)
    # A value cached by the version before this one must not be served.
    fake.store[f"gpc:dashboard:v2:{tenant.id}:8"] = '{"as_of": "old"}'
    repo = session.exec(select(Repository).where(Repository.tenant_id == tenant.id)).one()
    now = datetime.now(UTC)
    session.add(
        PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=8950,
            number=50,
            title="Large",
            state="merged",
            author_login="dash-bob",
            created_at=now - timedelta(days=30),
            updated_at=now,
            merged_at=now - timedelta(days=1),
            additions=350,
            deletions=75,
        )
    )
    session.commit()

    payload = client.get(URL).json()
    analytics = payload["analytics"]

    # The two merged pull requests of the seed have no recorded lines.
    assert analytics["pr_sizes"]["unknown_n"] == 2
    assert analytics["pr_sizes"]["buckets"][2] == {"key": "from_400", "count": 1}
    assert analytics["cycle_time"]["n"] == 3
    assert (
        analytics["open_age"]["issues"]["over_14"] == payload["kpis"]["stale_issue_count"]["value"]
    )
