"""Issue milestone metadata: normalization, webhook actions and backfill safety."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlmodel import Session, select

from app.ingestion.backfill import BackfillService
from app.ingestion.normalizer import normalize_issue
from app.ingestion.processor import process_raw_event
from app.models import Installation, Issue, RawEvent, Repository, Tenant

MILESTONE = {
    "number": 3,
    "title": "Sprint 3",
    "due_on": "2026-12-31T00:00:00Z",
}


def _issue_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": 9001,
        "number": 41,
        "title": "Ship milestone support",
        "state": "open",
        "user": {"login": "alice"},
        "assignees": [],
        "labels": [],
        "milestone": MILESTONE,
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-02T00:00:00Z",
        "closed_at": None,
    }
    payload.update(overrides)
    return payload


def test_normalize_issue_extracts_milestone_fields() -> None:
    data = normalize_issue(
        _issue_payload(), tenant_id=uuid.uuid4(), repo_id=uuid.uuid4()
    )
    assert data["milestone_number"] == 3
    assert data["milestone_title"] == "Sprint 3"
    assert data["milestone_due_on"] == date(2026, 12, 31)
    assert "milestone_assigned_at" not in data

    without = normalize_issue(
        _issue_payload(milestone=None), tenant_id=uuid.uuid4(), repo_id=uuid.uuid4()
    )
    assert without["milestone_number"] is None
    assert without["milestone_title"] is None
    assert without["milestone_due_on"] is None


def _seed(session: Session) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug="milestone-test", name="Milestone Test")
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=9911, account_login="acme"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9912,
        full_name="acme/milestones",
    )
    session.add(repo)
    session.commit()
    return tenant, repo


def _event(
    tenant: Tenant, repo: Repository, delivery: str, action: str, issue: dict[str, Any]
) -> RawEvent:
    return RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id=delivery,
        event_type="issues",
        payload_json={"action": action, "issue": issue},
        payload_hash=delivery.ljust(64, "0"),
    )


def test_webhook_milestoned_and_demilestoned_update_issue(session: Session) -> None:
    tenant, repo = _seed(session)
    created = _event(tenant, repo, "d1", "opened", _issue_payload(milestone=None))
    session.add(created)
    session.commit()
    assert process_raw_event(session, created) == "issue_upserted"
    session.commit()
    issue = session.exec(select(Issue)).one()
    assert issue.milestone_number is None
    assert issue.milestone_assigned_at is None

    milestoned = _event(tenant, repo, "d2", "milestoned", _issue_payload())
    session.add(milestoned)
    session.commit()
    assert process_raw_event(session, milestoned) == "issue_upserted"
    session.commit()
    session.refresh(issue)
    assert issue.milestone_number == 3
    assert issue.milestone_title == "Sprint 3"
    assert issue.milestone_due_on == date(2026, 12, 31)
    assert issue.milestone_assigned_at is not None

    demilestoned = _event(
        tenant, repo, "d3", "demilestoned", _issue_payload(milestone=None)
    )
    session.add(demilestoned)
    session.commit()
    assert process_raw_event(session, demilestoned) == "issue_upserted"
    session.commit()
    session.refresh(issue)
    assert issue.milestone_number is None
    assert issue.milestone_title is None
    assert issue.milestone_due_on is None
    assert issue.milestone_assigned_at is None


def test_backfill_upsert_preserves_webhook_milestone_assigned_at(session: Session) -> None:
    tenant, repo = _seed(session)
    assigned_at = datetime(2026, 12, 5, 9, 30, tzinfo=UTC)
    issue = Issue(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=9001,
        number=41,
        title="Ship milestone support",
        state="open",
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
        updated_at=datetime(2026, 12, 2, tzinfo=UTC),
        milestone_number=3,
        milestone_title="Sprint 3",
        milestone_due_on=date(2026, 12, 31),
        milestone_assigned_at=assigned_at,
    )
    session.add(issue)
    session.commit()

    class _NoopClient:
        def paginate(self, *args: Any, **kwargs: Any) -> list[list[dict[str, Any]]]:
            return []

    service = BackfillService(session, _NoopClient(), tenant_id=tenant.id, repo=repo)
    data = normalize_issue(_issue_payload(), tenant_id=tenant.id, repo_id=repo.id)
    assert "milestone_assigned_at" not in data
    service._upsert_issue(data)
    session.commit()
    session.refresh(issue)
    assert issue.milestone_number == 3
    assert issue.milestone_title == "Sprint 3"
    assert issue.milestone_assigned_at is not None
    assert issue.milestone_assigned_at.replace(tzinfo=UTC) == assigned_at
