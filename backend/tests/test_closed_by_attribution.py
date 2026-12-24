"""Issue closer attribution: normalization, webhooks, backfill, map (#148)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth.session import SessionData, create_session_token
from app.consents.service import grant_consent
from app.contributions.service import (
    CONSENT_VERSION,
    MAP_CONSENT_SCOPE,
    attributed_closed_counts,
)
from app.ingestion.backfill import BackfillService
from app.ingestion.normalizer import normalize_issue
from app.ingestion.processor import process_raw_event
from app.models import (
    Consent,
    Installation,
    Issue,
    Member,
    RawEvent,
    Repository,
    Tenant,
)

NOW = datetime(2026, 12, 10, tzinfo=UTC)


def _issue_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": 9101,
        "number": 51,
        "title": "Close with attribution",
        "state": "closed",
        "user": {"login": "alice"},
        "assignees": [{"login": "alice"}],
        "labels": [],
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-02T00:00:00Z",
        "closed_at": "2026-12-02T00:00:00Z",
    }
    payload.update(overrides)
    return payload


def _seed(session: Session, slug: str = "closer-test") -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=9700 + len(slug), account_login="acme"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9710 + len(slug),
        full_name="acme/attribution",
    )
    session.add(repo)
    session.flush()
    for gh_id, login in ((9001, "alice"), (9002, "bob"), (9003, "carol")):
        m = Member(
            tenant_id=tenant.id,
            github_id=gh_id,
            login=login,
            role="member",
            active=True,
        )
        session.add(m)
        session.flush()
        grant_consent(session, tenant.id, m.id, "ingestion")
    session.commit()
    return tenant, repo


def _event(
    tenant: Tenant,
    repo: Repository,
    delivery: str,
    action: str,
    issue: dict[str, Any],
    sender: str | None = None,
) -> RawEvent:
    payload: dict[str, Any] = {"action": action, "issue": issue}
    if sender is not None:
        payload["sender"] = {"login": sender}
    return RawEvent(
        tenant_id=tenant.id,
        repo_id=repo.id,
        delivery_id=delivery,
        event_type="issues",
        payload_json=payload,
        payload_hash=delivery.ljust(64, "0"),
    )


def test_normalize_issue_reads_closed_by_login() -> None:
    data = normalize_issue(
        _issue_payload(closed_by={"login": "bob"}),
        tenant_id=uuid.uuid4(),
        repo_id=uuid.uuid4(),
    )
    assert data["closed_by_login"] == "bob"

    without = normalize_issue(
        _issue_payload(closed_by=None),
        tenant_id=uuid.uuid4(),
        repo_id=uuid.uuid4(),
    )
    assert without["closed_by_login"] is None


def test_webhook_close_uses_sender_and_later_events_preserve_it(
    session: Session,
) -> None:
    tenant, repo = _seed(session)
    opened = _event(tenant, repo, "d1", "opened", _issue_payload(state="open", closed_at=None))
    session.add(opened)
    session.commit()
    assert process_raw_event(session, opened) == "issue_upserted"
    session.commit()
    issue = session.exec(select(Issue)).one()
    assert issue.closed_by_login is None

    closed = _event(
        tenant,
        repo,
        "d2",
        "closed",
        _issue_payload(closed_by={"login": "alice"}),
        sender="bob",
    )
    session.add(closed)
    session.commit()
    assert process_raw_event(session, closed) == "issue_upserted"
    session.commit()
    session.refresh(issue)
    assert issue.closed_by_login == "bob"

    # A later label event omits closed_by; it must not wipe attribution.
    labeled = _event(
        tenant,
        repo,
        "d3",
        "labeled",
        _issue_payload(closed_by=None),
        sender="carol",
    )
    session.add(labeled)
    session.commit()
    assert process_raw_event(session, labeled) == "issue_upserted"
    session.commit()
    session.refresh(issue)
    assert issue.closed_by_login == "bob"

    reopened = _event(
        tenant, repo, "d4", "reopened", _issue_payload(state="open", closed_at=None), "bob"
    )
    session.add(reopened)
    session.commit()
    assert process_raw_event(session, reopened) == "issue_upserted"
    session.commit()
    session.refresh(issue)
    assert issue.closed_by_login is None


def test_webhook_close_without_sender_falls_back_to_issue_closed_by(
    session: Session,
) -> None:
    tenant, repo = _seed(session)
    closed = _event(
        tenant,
        repo,
        "d1",
        "closed",
        _issue_payload(closed_by={"login": "carol"}),
    )
    session.add(closed)
    session.commit()
    assert process_raw_event(session, closed) == "issue_upserted"
    session.commit()
    issue = session.exec(select(Issue)).one()
    assert issue.closed_by_login == "carol"


class _NoopClient:
    def paginate(self, *args: Any, **kwargs: Any) -> list[list[dict[str, Any]]]:
        return []


def test_backfill_sets_closer_and_preserves_existing_attribution(
    session: Session,
) -> None:
    tenant, repo = _seed(session)
    issue = Issue(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=9101,
        number=51,
        title="Close with attribution",
        state="closed",
        author_login="alice",
        assignee_logins=["alice"],
        created_at=NOW,
        updated_at=NOW,
        closed_at=NOW,
        closed_by_login="bob",
    )
    session.add(issue)
    session.commit()
    service = BackfillService(session, _NoopClient(), tenant_id=tenant.id, repo=repo)

    # Issue list without closed_by must keep the webhook attribution.
    missing = normalize_issue(_issue_payload(closed_by=None), tenant_id=tenant.id, repo_id=repo.id)
    assert missing["closed_by_login"] is None
    service._upsert_issue(missing)
    session.commit()
    session.refresh(issue)
    assert issue.closed_by_login == "bob"

    # A payload with closed_by updates the attribution.
    present = normalize_issue(
        _issue_payload(closed_by={"login": "carol"}),
        tenant_id=tenant.id,
        repo_id=repo.id,
    )
    service._upsert_issue(present)
    session.commit()
    session.refresh(issue)
    assert issue.closed_by_login == "carol"


def test_attributed_closed_counts_prefers_closer_and_falls_back() -> None:
    counts = attributed_closed_counts(
        [
            ("bob", ["alice"]),
            (None, ["alice", "carol"]),
            ("dependabot[bot]", ["alice"]),
            ("", []),
        ]
    )
    assert counts == {"bob": 1, "alice": 1, "carol": 1}


def _member(session: Session, tenant: Tenant, github_id: int, login: str, consent: str) -> Member:
    member = Member(tenant_id=tenant.id, github_id=github_id, login=login, role="member")
    session.add(member)
    session.commit()
    session.refresh(member)
    if consent == "granted":
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item=MAP_CONSENT_SCOPE,
                consent_version=CONSENT_VERSION,
                granted_at=NOW,
            )
        )
        session.commit()
    return member


def _closed_issue(
    session: Session,
    tenant: Tenant,
    repo: Repository,
    github_id: int,
    *,
    assignees: list[str],
    closer: str | None,
    state: str = "closed",
) -> None:
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=github_id,
            number=github_id % 10000,
            title=f"Issue {github_id}",
            state=state,
            author_login="alice",
            assignee_logins=assignees,
            created_at=NOW,
            updated_at=NOW,
            closed_at=NOW if state == "closed" else None,
            closed_by_login=closer,
        )
    )
    session.commit()


def test_contribution_map_uses_closer_with_consent_and_tenant_scope(
    client: TestClient, session: Session
) -> None:
    tenant, repo = _seed(session, "closer-map")
    other_tenant, other_repo = _seed(session, "closer-map-other")
    alice = _member(session, tenant, 9801, "alice", "granted")
    _member(session, tenant, 9802, "bob", "granted")
    _member(session, tenant, 9803, "carol", "none")
    _member(session, other_tenant, 9891, "alice", "granted")

    _closed_issue(session, tenant, repo, 8001, assignees=["alice"], closer="bob")
    _closed_issue(session, tenant, repo, 8002, assignees=["alice"], closer=None)
    _closed_issue(session, tenant, repo, 8003, assignees=["alice"], closer="carol")
    _closed_issue(session, tenant, repo, 8004, assignees=["alice"], closer="dependabot[bot]")
    _closed_issue(session, tenant, repo, 8005, assignees=["bob"], closer="bob", state="open")
    _closed_issue(session, other_tenant, other_repo, 8006, assignees=["alice"], closer="alice")

    token = create_session_token(
        SessionData(
            github_id=alice.github_id,
            login="alice",
            tenant_slug=tenant.slug,
            role="member",
        )
    )
    client.cookies.set("gpc_session", token)
    response = client.get(f"/api/v1/tenants/{tenant.slug}/contribution-map")
    assert response.status_code == 200
    body = response.json()
    assert [row["login"] for row in body["members"]] == ["alice", "bob"]
    by_login = {row["login"]: row for row in body["members"]}
    assert by_login["alice"]["issues_closed"] == 1
    assert by_login["bob"]["issues_closed"] == 1
    assert set(by_login["alice"].keys()) == {
        "login",
        "prs_opened",
        "reviews",
        "issues_closed",
        "commits",
    }
