"""Consent API and withdrawal semantics (ADR-013, #145)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.auth.session import SessionData, create_session_token
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_AI_SIGNAL,
    SCOPE_CONTRIBUTION_MAP,
    SCOPE_INGESTION,
    SCOPE_PULSE,
    has_active_consent,
)
from app.ingestion.ai_signal import ai_flag_enabled
from app.ingestion.retention import run_retention
from app.models import (
    AuditLog,
    Commit,
    Consent,
    Finding,
    Installation,
    Issue,
    Member,
    PullRequest,
    PulseResponse,
    Repository,
    Review,
    Tenant,
)
from app.rules.runner import run_rules_for_tenant

SLUG = "consent-test"


def _login(client: TestClient, github_id: int, role: str, slug: str = SLUG) -> None:
    token = create_session_token(
        SessionData(github_id=github_id, login="whoever", tenant_slug=slug, role=role)
    )
    client.cookies.set("gpc_session", token)


def _seed_member(session: Session, tenant: Tenant, github_id: int, login: str) -> Member:
    member = Member(
        tenant_id=tenant.id, github_id=github_id, login=login, role="member"
    )
    session.add(member)
    session.commit()
    session.refresh(member)
    return member


def _seed_tenant(session: Session, slug: str = SLUG) -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=9501, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=9502,
        full_name="duyendojhs/consents",
    )
    session.add(repo)
    session.commit()
    return tenant, repo


def _seed_activity(
    session: Session, tenant: Tenant, repo: Repository, now: datetime
) -> None:
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=6001,
        number=61,
        title="Feature work",
        state="open",
        author_login="alice",
        created_at=now - timedelta(days=1),
        updated_at=now - timedelta(days=1),
    )
    session.add(pr)
    session.commit()
    session.add(
        Review(
            tenant_id=tenant.id,
            pr_id=pr.id,
            github_id=6002,
            reviewer_login="alice",
            state="APPROVED",
            submitted_at=now - timedelta(days=1),
        )
    )
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=6003,
            number=63,
            title="Issue",
            state="closed",
            author_login="bob",
            assignee_logins=["alice"],
            created_at=now - timedelta(days=2),
            updated_at=now - timedelta(days=1),
            closed_at=now - timedelta(days=1),
        )
    )
    session.add(
        Commit(
            tenant_id=tenant.id,
            repo_id=repo.id,
            sha="c0ffee1",
            author_login="alice",
            committed_at=now - timedelta(days=1),
            message_subject="work",
        )
    )
    session.commit()


def test_new_member_has_no_opt_in_and_withdrawing_b_hides_map_row(
    client: TestClient, session: Session
) -> None:
    tenant, repo = _seed_tenant(session)
    now = datetime.now(UTC)
    alice = _seed_member(session, tenant, 9001, "alice")
    _seed_member(session, tenant, 9002, "bob")
    _seed_activity(session, tenant, repo, now)
    _login(client, 9001, "owner")

    state = client.get(f"/api/v1/tenants/{SLUG}/me/consents").json()
    assert state["version"] == CONSENT_VERSION
    assert [scope["scope"] for scope in state["scopes"]] == [
        SCOPE_INGESTION,
        SCOPE_CONTRIBUTION_MAP,
        SCOPE_AI_SIGNAL,
        SCOPE_PULSE,
    ]
    assert all(scope["granted"] is False for scope in state["scopes"])
    assert all(
        scope["granted_at"] is None and scope["withdrawn_at"] is None
        for scope in state["scopes"]
    )
    # No default opt-in: nobody appears on the map yet.
    assert client.get(f"/api/v1/tenants/{SLUG}/contribution-map").json()["members"] == []

    # Explicit opt-in using the brief alias "b".
    granted = client.post(
        f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "b"}
    )
    assert granted.status_code == 200
    body = granted.json()
    assert body["scope"] == SCOPE_CONTRIBUTION_MAP
    assert body["alias"] == "b"
    assert body["granted"] is True and body["changed"] is True
    assert body["version"] == CONSENT_VERSION
    members = client.get(f"/api/v1/tenants/{SLUG}/contribution-map").json()["members"]
    assert [row["login"] for row in members] == ["alice"]

    # Idempotent grant: no duplicate active row.
    again = client.post(f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "b"})
    assert again.json()["changed"] is False

    # Withdraw (b): row disappears immediately; other pages stay 200.
    withdrawn = client.post(f"/api/v1/tenants/{SLUG}/me/consents/b/withdraw")
    assert withdrawn.status_code == 200
    wbody = withdrawn.json()
    assert wbody["scope"] == SCOPE_CONTRIBUTION_MAP
    assert wbody["granted"] is False and wbody["changed"] is True
    assert wbody["withdrawn_at"] is not None
    assert client.get(f"/api/v1/tenants/{SLUG}/contribution-map").json()["members"] == []
    assert client.get(f"/api/v1/tenants/{SLUG}/findings").status_code == 200
    assert client.get(f"/api/v1/tenants/{SLUG}/exports/progress.md").status_code == 200

    # Re-grant after withdrawal creates a new active row and keeps history.
    regranted = client.post(f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "b"})
    assert regranted.json()["changed"] is True and regranted.json()["granted"] is True
    history = session.exec(
        select(Consent).where(
            Consent.member_id == alice.id, Consent.scope_item == SCOPE_CONTRIBUTION_MAP
        )
    ).all()
    assert len(history) == 2
    assert sum(1 for row in history if row.withdrawn_at is not None) == 1
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is True

    actions = [row.action for row in session.exec(select(AuditLog)).all()]
    assert actions.count("consent.granted") == 2
    assert actions.count("consent.withdrawn") == 1


def test_consents_are_scoped_per_member_tenant_and_scope(
    client: TestClient, session: Session
) -> None:
    tenant, _repo = _seed_tenant(session)
    _seed_member(session, tenant, 9001, "alice")
    _seed_member(session, tenant, 9002, "bob")
    _login(client, 9001, "owner")
    client.post(f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "c"})

    # Bob has his own (empty) consent state.
    _login(client, 9002, "member")
    bob_state = client.get(f"/api/v1/tenants/{SLUG}/me/consents").json()
    assert all(scope["granted"] is False for scope in bob_state["scopes"])

    # Unknown scope is rejected on both grant and withdraw.
    _login(client, 9001, "owner")
    assert (
        client.post(
            f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "marketing"}
        ).status_code
        == 422
    )
    assert (
        client.post(f"/api/v1/tenants/{SLUG}/me/consents/marketing/withdraw").status_code
        == 422
    )
    # Viewer cannot change consents.
    _login(client, 9001, "viewer")
    assert (
        client.post(
            f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "b"}
        ).status_code
        == 403
    )
    # Another tenant slug is denied.
    _login(client, 9001, "owner", slug="other-tenant")
    assert client.get(f"/api/v1/tenants/{SLUG}/me/consents").status_code == 403


def _seed_ai_scenario(
    session: Session, tenant: Tenant, repo: Repository, now: datetime
) -> tuple[PullRequest, Commit]:
    alice = _seed_member(session, tenant, 9001, "alice")
    _seed_member(session, tenant, 9002, "bob")
    for member in (alice,):
        session.add(
            Consent(
                tenant_id=tenant.id,
                member_id=member.id,
                scope_item=SCOPE_AI_SIGNAL,
                consent_version=CONSENT_VERSION,
            )
        )
    bob = session.exec(select(Member).where(Member.login == "bob")).one()
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=bob.id,
            scope_item=SCOPE_AI_SIGNAL,
            consent_version=CONSENT_VERSION,
        )
    )
    created = now - timedelta(hours=1)
    pr = PullRequest(
        tenant_id=tenant.id,
        repo_id=repo.id,
        github_id=6101,
        number=101,
        title="Large AI-assisted change",
        state="open",
        author_login="alice",
        created_at=created,
        updated_at=created,
        additions=300,
        deletions=150,
        ai_signal=True,
        ai_signal_reason="branch_prefix",
    )
    session.add(pr)
    session.commit()
    session.add(
        Review(
            tenant_id=tenant.id,
            pr_id=pr.id,
            github_id=6102,
            reviewer_login="bob",
            state="APPROVED",
            submitted_at=created + timedelta(minutes=2),
        )
    )
    commit = Commit(
        tenant_id=tenant.id,
        repo_id=repo.id,
        sha="a1b2c3d",
        author_login="alice",
        committed_at=created,
        message_subject="ai work",
        ai_coauthored=True,
    )
    session.add(commit)
    session.commit()
    return pr, commit


def test_withdrawing_c_clears_ai_signals_and_reruns_rules_without_annotation(
    client: TestClient, session: Session
) -> None:
    tenant, repo = _seed_tenant(session, slug="consent-ai")
    now = datetime.now(UTC)
    pr, commit = _seed_ai_scenario(session, tenant, repo, now)
    assert ai_flag_enabled(session, tenant.id) is True

    run_rules_for_tenant(session, tenant.id, as_of=now)
    session.commit()
    finding = session.exec(
        select(Finding).where(Finding.rule_id == "review_too_fast")
    ).one()
    assert finding.evidence_json.get("ai_annotation") == "branch_prefix"

    _login(client, 9001, "owner", slug="consent-ai")
    response = client.post(
        f"/api/v1/tenants/{'consent-ai'}/me/consents/c/withdraw"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == SCOPE_AI_SIGNAL
    assert body["changed"] is True
    assert body["rules_error"] is None
    assert body["ai_signals_cleared"] == {"prs_cleared": 1, "commits_cleared": 1}

    session.expire_all()
    assert ai_flag_enabled(session, tenant.id) is False
    pr_row = session.get(PullRequest, pr.id)
    commit_row = session.get(Commit, commit.id)
    assert pr_row is not None and pr_row.ai_signal is False
    assert pr_row.ai_signal_reason is None
    assert commit_row is not None and commit_row.ai_coauthored is False
    # Rule still fires, now without the AI annotation.
    refreshed = session.get(Finding, finding.id)
    assert refreshed is not None
    assert refreshed.status == "open"
    assert refreshed.rule_id == "review_too_fast"
    assert "ai_annotation" not in refreshed.evidence_json


def test_withdrawing_a_schedules_purge_and_sweep_is_backstop(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed_tenant(session, slug="consent-ingest")
    now = datetime.now(UTC)
    alice = _seed_member(session, tenant, 9001, "alice")
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=alice.id,
            scope_item=SCOPE_INGESTION,
            consent_version=CONSENT_VERSION,
        )
    )
    _seed_activity(session, tenant, repo, now)
    session.commit()
    scheduled: list[tuple[str, str]] = []

    async def fake_enqueue(tenant_id: str, member_id: str) -> bool:
        scheduled.append((tenant_id, member_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", fake_enqueue)
    _login(client, 9001, "owner", slug="consent-ingest")
    response = client.post(
        f"/api/v1/tenants/{'consent-ingest'}/me/consents/ingestion/withdraw"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == SCOPE_INGESTION
    assert body["purge"] == "scheduled"
    assert scheduled == [(str(tenant.id), str(alice.id))]

    # Not anonymized yet: the worker job or the daily sweep finishes it.
    session.expire_all()
    still = session.get(Member, alice.id)
    assert still is not None and still.login == "alice" and still.active is True

    counts = run_retention(session, now=now)
    assert counts["members_purged"] == 1
    session.expire_all()
    purged = session.get(Member, alice.id)
    assert purged is not None
    assert purged.login.startswith("withdrawn-")
    assert purged.active is False
    issue = session.exec(select(Issue).where(Issue.github_id == 6003)).one()
    assert issue.author_login == "bob"  # other member untouched
    assert session.exec(select(Issue).where(Issue.title == "Issue")).one()
    actions = [row.action for row in session.exec(select(AuditLog)).all()]
    assert "consent.withdrawn" in actions
    assert "member.personal_data_purged" in actions

    # Second sweep is a no-op.
    assert run_retention(session, now=now)["members_purged"] == 0


def test_withdrawing_a_purges_inline_when_worker_unavailable(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed_tenant(session, slug="consent-inline")
    now = datetime.now(UTC)
    alice = _seed_member(session, tenant, 9001, "alice")
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=alice.id,
            scope_item=SCOPE_INGESTION,
            consent_version=CONSENT_VERSION,
        )
    )
    session.add(
        Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=6201,
            number=201,
            title="Authored by alice",
            state="open",
            author_login="alice",
            created_at=now - timedelta(days=1),
            updated_at=now - timedelta(days=1),
        )
    )
    session.commit()

    async def failing_enqueue(tenant_id: str, member_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", failing_enqueue)
    _login(client, 9001, "owner", slug="consent-inline")
    body = client.post(
        f"/api/v1/tenants/{'consent-inline'}/me/consents/a/withdraw"
    ).json()
    assert body["scope"] == SCOPE_INGESTION
    assert body["purge"] == "completed"

    session.expire_all()
    purged = session.get(Member, alice.id)
    assert purged is not None and purged.login.startswith("withdrawn-")
    issue = session.exec(select(Issue).where(Issue.github_id == 6201)).one()
    assert issue.author_login is None
    # The sweep no longer sees the already-anonymized member.
    assert run_retention(session, now=now)["members_purged"] == 0


def test_withdrawing_ingestion_still_deletes_pulse_rows_inline(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, _repo = _seed_tenant(session, slug="consent-ingest-pulse")
    alice = _seed_member(session, tenant, 9001, "alice")
    week = date(2026, 12, 7)
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=alice.id,
            scope_item=SCOPE_INGESTION,
            consent_version=CONSENT_VERSION,
        )
    )
    session.add(
        PulseResponse(
            tenant_id=tenant.id,
            week_start=week,
            respondent_key=respondent_key_for(alice.id, week),
            satisfaction=4,
            learning=4,
            support=4,
        )
    )
    session.commit()

    async def failing_enqueue(tenant_id: str, member_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", failing_enqueue)
    _login(client, 9001, "owner", slug="consent-ingest-pulse")
    body = client.post(
        "/api/v1/tenants/consent-ingest-pulse/me/consents/ingestion/withdraw"
    ).json()
    assert body["scope"] == SCOPE_INGESTION
    assert body["purge"] == "completed"
    assert session.exec(select(PulseResponse)).all() == []
