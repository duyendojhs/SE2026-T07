"""`GET /progress?weeks=` windows, weekly review values and cache per window (#320)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_dashboard_progress_api import (
    _install_fake_redis,
    _login,
    _seed_dashboard_data,
    _seed_tenant,
)

from app.metrics.cache import invalidate_dashboard_cache, progress_key
from app.models import Issue, Tenant

SLUG = "progress-window"
URL = f"/api/v1/tenants/{SLUG}/progress"


def _setup(client: TestClient, session: Session) -> Tenant:
    tenant, repo = _seed_tenant(session, SLUG, 8601)
    _seed_dashboard_data(session, tenant, repo, datetime.now(UTC))
    _login(client, SLUG)
    return tenant


def test_window_parameter_keeps_the_present_response_by_default(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    _setup(client, session)

    at = {"as_of": datetime.now(UTC).isoformat()}

    default = client.get(URL, params=at).json()

    assert default["weeks"] == 4
    assert len(default["series"]) == 4
    # Seed, last week: two merged pull requests, four closed issues, and one
    # open pull request first reviewed 24 hours after it was opened.
    last = default["series"][-1]
    assert (last["prs_merged"], last["issues_opened"], last["issues_closed"]) == (2, 0, 4)
    assert last["first_review_n"] == 1
    assert last["first_review_median_hours"] == 24.0
    assert default["series"][0]["first_review_median_hours"] is None
    assert default["series"][0]["first_review_n"] == 0
    for weeks in (8, 22):
        payload = client.get(URL, params={**at, "weeks": weeks}).json()
        assert payload["weeks"] == weeks
        assert len(payload["series"]) == weeks
        assert payload["series"][-4:] == default["series"]
        for key in ("milestones", "milestone_forecasts", "scope_change", "throughput_fallback"):
            assert payload[key] == default[key], key
    for bad in ("0", "5", "abc"):
        assert client.get(URL, params={"weeks": bad}).status_code == 422, bad


def test_cache_is_separate_per_window_and_cleared_together(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _install_fake_redis(monkeypatch)
    tenant = _setup(client, session)
    fake.store[f"gpc:progress:{tenant.id}"] = '{"weeks": "old"}'

    first = {weeks: client.get(URL, params={"weeks": weeks}).json() for weeks in (4, 8, 22)}

    assert first[4]["weeks"] == 4
    for weeks in (4, 8, 22):
        assert progress_key(tenant.id, weeks) in fake.store
        assert client.get(URL, params={"weeks": weeks}).json() == first[weeks]
    assert fake.sets == 3
    invalidate_dashboard_cache(tenant.id)
    assert [key for key in fake.store if ":v2:" in key] == []


def test_burnup_reads_the_due_date_and_ends_on_the_milestone_numbers(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    tenant = _setup(client, session)
    today = datetime.now(UTC).date()
    for issue in session.exec(select(Issue).where(Issue.tenant_id == tenant.id)).all():
        issue.milestone_due_on = today + timedelta(days=1)
        session.add(issue)
    session.commit()

    body = client.get(URL).json()

    # Seed: eight issues in one milestone, four closed two days ago, assigned
    # one day ago, so only the last point has them.
    [burnup] = body["burnup"]
    present = body["milestones"][0]["meta"]
    assert burnup["milestone"] == present["milestone"] == "Sprint 1"
    assert burnup["due_on"] == (today + timedelta(days=1)).isoformat()
    assert 0.0 < burnup["time_elapsed_percent"] < 100.0
    assert burnup["undated_closed_n"] == 0
    assert burnup["points"] == [{"week_end": body["as_of"], "scope": 8, "completed": 4}]
    assert (present["total"], present["done"]) == (8, 4)


def test_progress_without_milestones_has_no_burnup(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_fake_redis(monkeypatch)
    _seed_tenant(session, SLUG, 8601)
    _login(client, SLUG)

    assert client.get(URL).json()["burnup"] == []
