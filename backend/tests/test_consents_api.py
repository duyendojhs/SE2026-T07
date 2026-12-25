"""Consent API and withdrawal semantics (ADR-013, #145)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import worker as worker_module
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
    member = Member(tenant_id=tenant.id, github_id=github_id, login=login, role="member")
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


def _seed_activity(session: Session, tenant: Tenant, repo: Repository, now: datetime) -> None:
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
        scope["granted_at"] is None and scope["withdrawn_at"] is None for scope in state["scopes"]
    )
    # No default opt-in: nobody appears on the map yet.
    assert client.get(f"/api/v1/tenants/{SLUG}/contribution-map").json()["members"] == []

    # Explicit opt-in using the brief alias "b".
    granted = client.post(f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "b"})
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
        client.post(f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "marketing"}).status_code
        == 422
    )
    assert client.post(f"/api/v1/tenants/{SLUG}/me/consents/marketing/withdraw").status_code == 422
    # Viewer cannot change consents.
    _login(client, 9001, "viewer")
    assert (
        client.post(f"/api/v1/tenants/{SLUG}/me/consents", json={"scope": "b"}).status_code == 403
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
    finding = session.exec(select(Finding).where(Finding.rule_id == "review_too_fast")).one()
    assert finding.evidence_json.get("ai_annotation") == "branch_prefix"

    _login(client, 9001, "owner", slug="consent-ai")
    response = client.post(f"/api/v1/tenants/{'consent-ai'}/me/consents/c/withdraw")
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


def test_withdrawing_c_redacts_internal_rules_exception_from_response(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed_tenant(session, slug="consent-ai-err")
    _seed_ai_scenario(session, tenant, repo, datetime.now(UTC))

    def _boom(_session: Session, _tenant_id: object) -> tuple[None, str]:
        return None, "sqlite3.OperationalError: /internal/secret.db locked"

    monkeypatch.setattr("app.api.consents.execute_rules", _boom)
    _login(client, 9001, "owner", slug="consent-ai-err")
    response = client.post("/api/v1/tenants/consent-ai-err/me/consents/c/withdraw")
    assert response.status_code == 200
    body = response.json()
    assert body["rules_error"] == "rules_rerun_failed"
    assert "OperationalError" not in response.text
    assert "/internal/secret.db" not in response.text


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
    scheduled: list[tuple[str, str, str]] = []

    async def fake_enqueue(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        scheduled.append((tenant_id, member_id, withdrawn_consent_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", fake_enqueue)
    _login(client, 9001, "owner", slug="consent-ingest")
    response = client.post(f"/api/v1/tenants/{'consent-ingest'}/me/consents/ingestion/withdraw")
    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == SCOPE_INGESTION
    assert body["purge"] == "scheduled"
    withdrawn_consent = session.exec(
        select(Consent).where(
            Consent.tenant_id == tenant.id,
            Consent.member_id == alice.id,
            Consent.scope_item == SCOPE_INGESTION,
        )
    ).one()
    assert scheduled == [(str(tenant.id), str(alice.id), str(withdrawn_consent.id))]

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

    async def failing_enqueue(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", failing_enqueue)
    _login(client, 9001, "owner", slug="consent-inline")
    body = client.post(f"/api/v1/tenants/{'consent-inline'}/me/consents/a/withdraw").json()
    assert body["scope"] == SCOPE_INGESTION
    assert body["purge"] == "completed"

    session.expire_all()
    purged = session.get(Member, alice.id)
    assert purged is not None and purged.login.startswith("withdrawn-")
    issue = session.exec(select(Issue).where(Issue.github_id == 6201)).one()
    assert issue.author_login is None
    # The sweep no longer sees the already-anonymized member.
    assert run_retention(session, now=now)["members_purged"] == 0


def test_stale_purge_preserves_explicit_regrant_and_subsequent_withdrawal(
    client: TestClient, session: Session, engine: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from sqlalchemy.engine import Engine

    assert isinstance(engine, Engine)
    tenant, repo = _seed_tenant(session, slug="consent-regrant-race")
    now = datetime.now(UTC)
    alice = _seed_member(session, tenant, 9001, "alice")
    _seed_activity(session, tenant, repo, now)
    scheduled: list[tuple[str, str, str]] = []

    async def capture_enqueue(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        scheduled.append((tenant_id, member_id, withdrawn_consent_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture_enqueue)
    monkeypatch.setattr(worker_module, "engine", engine)
    _login(client, 9001, "owner", slug="consent-regrant-race")

    assert client.post(
        "/api/v1/tenants/consent-regrant-race/me/consents", json={"scope": "a"}
    ).is_success
    assert client.post(
        "/api/v1/tenants/consent-regrant-race/me/consents", json={"scope": "b"}
    ).is_success
    first_withdraw = client.post("/api/v1/tenants/consent-regrant-race/me/consents/a/withdraw")
    assert first_withdraw.json()["purge"] == "scheduled"
    assert len(scheduled) == 1
    first_consent_id = scheduled[0][2]

    # Member explicitly re-grants before the delayed purge job runs.
    regrant = client.post("/api/v1/tenants/consent-regrant-race/me/consents", json={"scope": "a"})
    assert regrant.json()["changed"] is True

    # Both the generation-tagged job and a legacy 2-arg job must skip.
    stale_result = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id), first_consent_id)
    )
    assert stale_result["status"] == "skipped_regranted"
    legacy_result = asyncio.run(worker_module.purge_member_job({}, str(tenant.id), str(alice.id)))
    assert legacy_result["status"] == "skipped_regranted"

    session.expire_all()
    assert has_active_consent(session, alice.id, SCOPE_INGESTION) is True
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is True
    still_alice = session.get(Member, alice.id)
    assert still_alice is not None and still_alice.login == "alice" and still_alice.active is True
    assert run_retention(session, now=now)["members_purged"] == 0

    # A second withdrawal schedules a distinct consent generation and purges cleanly.
    second_withdraw = client.post("/api/v1/tenants/consent-regrant-race/me/consents/a/withdraw")
    assert second_withdraw.json()["purge"] == "scheduled"
    assert len(scheduled) == 2
    second_consent_id = scheduled[1][2]
    assert second_consent_id != first_consent_id

    # Stale job from cycle 1 runs after cycle 2 withdrawal: purges once; cycle 2 job is a no-op.
    cycle1_late = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id), first_consent_id)
    )
    assert cycle1_late["status"] == "purged"
    cycle2_retry = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id), second_consent_id)
    )
    assert cycle2_retry["status"] == "skipped_already_purged"
    session.expire_all()
    purged_audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert len(purged_audits) == 1
    assert has_active_consent(session, alice.id, SCOPE_INGESTION) is False


def test_inline_fallback_skips_purge_if_regranted_during_enqueue(
    client: TestClient, session: Session, engine: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed_tenant(session, slug="consent-inline-race")
    now = datetime.now(UTC)
    alice = _seed_member(session, tenant, 9001, "alice")
    _seed_activity(session, tenant, repo, now)
    _login(client, 9001, "owner", slug="consent-inline-race")
    assert client.post(
        "/api/v1/tenants/consent-inline-race/me/consents", json={"scope": "a"}
    ).is_success

    async def regrant_then_fail(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        from sqlalchemy.engine import Engine

        from app.consents.service import grant_consent

        assert isinstance(engine, Engine)
        with Session(engine) as other:
            grant_consent(other, tenant.id, alice.id, SCOPE_INGESTION)
            other.commit()
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", regrant_then_fail)
    body = client.post("/api/v1/tenants/consent-inline-race/me/consents/a/withdraw").json()
    assert body["purge"] == "skipped_regranted"
    session.expire_all()
    assert has_active_consent(session, alice.id, SCOPE_INGESTION) is True
    still_alice = session.get(Member, alice.id)
    assert still_alice is not None and still_alice.login == "alice" and still_alice.active is True


@pytest.mark.parametrize(
    "scenario", ["sweep", "retry", "control", "old_retry_vs_new_pending", "empty_cycle2"]
)
def test_second_cycle_and_completed_replay_use_purged_at(
    client: TestClient,
    session: Session,
    engine: object,
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    import asyncio

    from sqlalchemy.engine import Engine

    from app.models import PulseResponse

    assert isinstance(engine, Engine)
    tenant, _repo = _seed_tenant(session, slug=f"consent-c5-{scenario}")
    alice = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner", slug=f"consent-c5-{scenario}")
    jobs: list[tuple[str, str, str]] = []

    async def capture(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        jobs.append((tenant_id, member_id, withdrawn_consent_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture)
    monkeypatch.setattr(worker_module, "engine", engine)
    base = f"/api/v1/tenants/consent-c5-{scenario}"

    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    first_result = asyncio.run(worker_module.purge_member_job({}, *jobs[0]))
    assert first_result["status"] == "purged"
    session.expire_all()
    c1 = session.get(Consent, __import__("uuid").UUID(jobs[0][2]))
    assert c1 is not None and c1.purged_at is not None
    c1_purged_at = c1.purged_at
    purged_alice = session.get(Member, alice.id)
    assert purged_alice is not None and purged_alice.active is False

    if scenario != "retry":
        assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    if scenario != "empty_cycle2":
        assert client.post(f"{base}/me/consents", json={"scope": "b"}).json()["changed"] is True
        assert client.post(f"{base}/me/consents", json={"scope": "d"}).json()["changed"] is True
        pulse_resp = client.post(
            f"{base}/pulse/responses",
            json={"satisfaction": 4, "learning": 4, "support": 4},
        )
        assert pulse_resp.status_code == 201, pulse_resp.text

    if scenario == "retry":
        replay = asyncio.run(worker_module.purge_member_job({}, *jobs[0]))
        assert replay["status"] == "skipped_already_purged"
        session.expire_all()
        c1_after = session.get(Consent, c1.id)
        assert c1_after is not None and c1_after.purged_at == c1_purged_at
        pulse_count = len(
            session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all()
        )
        active_b = has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP)
        audit_count = len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
        )
        assert (pulse_count, active_b, audit_count) == (1, True, 1)
        return

    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    assert len(jobs) == 2

    if scenario == "old_retry_vs_new_pending":
        old_replay = asyncio.run(worker_module.purge_member_job({}, *jobs[0]))
        assert old_replay["status"] == "skipped_already_purged"
        session.expire_all()
        c2_still = session.get(Consent, __import__("uuid").UUID(jobs[1][2]))
        assert c2_still is not None and c2_still.purged_at is None
        assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is True
        assert (
            len(
                session.exec(
                    select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)
                ).all()
            )
            == 1
        )
        second_run = asyncio.run(worker_module.purge_member_job({}, *jobs[1]))
        assert second_run["status"] == "purged"
    elif scenario == "control":
        second_run = asyncio.run(worker_module.purge_member_job({}, *jobs[1]))
        assert second_run["status"] == "purged"
    else:
        swept = run_retention(session, now=datetime.now(UTC) + timedelta(hours=25))[
            "members_purged"
        ]
        assert swept == 1
        assert (
            run_retention(session, now=datetime.now(UTC) + timedelta(hours=49))["members_purged"]
            == 0
        )

    session.expire_all()
    c2_done = session.get(Consent, __import__("uuid").UUID(jobs[1][2]))
    assert c2_done is not None and c2_done.purged_at is not None
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 0
    )
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is False
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert len(audits) == 2


def test_audit_failure_rolls_back_purge_and_retry_succeeds(
    client: TestClient, session: Session, engine: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from sqlalchemy.engine import Engine

    from app.audit.service import AuditService
    from app.models import PulseResponse

    assert isinstance(engine, Engine)
    tenant, _repo = _seed_tenant(session, slug="consent-rollback")
    alice = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner", slug="consent-rollback")
    jobs: list[tuple[str, str, str]] = []

    async def capture(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        jobs.append((tenant_id, member_id, withdrawn_consent_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture)
    monkeypatch.setattr(worker_module, "engine", engine)

    assert client.post(
        "/api/v1/tenants/consent-rollback/me/consents", json={"scope": "a"}
    ).is_success
    assert client.post(
        "/api/v1/tenants/consent-rollback/me/consents", json={"scope": "b"}
    ).is_success
    assert client.post(
        "/api/v1/tenants/consent-rollback/me/consents", json={"scope": "d"}
    ).is_success
    assert (
        client.post(
            "/api/v1/tenants/consent-rollback/pulse/responses",
            json={"satisfaction": 5, "learning": 5, "support": 5},
        ).status_code
        == 201
    )
    assert (
        client.post("/api/v1/tenants/consent-rollback/me/consents/a/withdraw").json()["purge"]
        == "scheduled"
    )

    original_append = AuditService.append

    def boom(self: AuditService, *args: object, **kwargs: object) -> object:
        if kwargs.get("action") == "member.personal_data_purged":
            raise RuntimeError("simulated audit failure")
        return original_append(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(AuditService, "append", boom)
    with pytest.raises(RuntimeError, match="simulated audit failure"):
        asyncio.run(worker_module.purge_member_job({}, *jobs[0]))

    session.expire_all()
    still = session.get(Member, alice.id)
    assert still is not None and still.login == "alice" and still.active is True
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 1
    )
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is True
    consent_row = session.get(Consent, __import__("uuid").UUID(jobs[0][2]))
    assert consent_row is not None and consent_row.purged_at is None

    monkeypatch.setattr(AuditService, "append", original_append)
    retry = asyncio.run(worker_module.purge_member_job({}, *jobs[0]))
    assert retry["status"] == "purged"
    session.expire_all()
    assert (
        len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
        )
        == 1
    )
    done_row = session.get(Consent, __import__("uuid").UUID(jobs[0][2]))
    assert done_row is not None and done_row.purged_at is not None


@pytest.mark.parametrize("mode", ["legacy2", "legacy3", "legacy_sweep", "legacy_inline"])
def test_f07_ambiguous_legacy_withdrawal_is_never_replayed_destructively(
    client: TestClient,
    session: Session,
    engine: object,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    import asyncio
    import uuid

    from sqlalchemy.engine import Engine

    from app.ingestion.retention import check_legacy_withdrawal_rollout
    from app.models import PulseResponse

    assert isinstance(engine, Engine)
    slug = f"consent-f07-{mode}"
    tenant, _repo = _seed_tenant(session, slug=slug)
    alice = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner", slug=slug)
    jobs: list[tuple[str, str, str]] = []
    use_inline = False

    async def capture_or_fail(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        jobs.append((tenant_id, member_id, withdrawn_consent_id))
        return not use_inline

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture_or_fail)
    monkeypatch.setattr(worker_module, "engine", engine)
    base = f"/api/v1/tenants/{slug}"

    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    assert asyncio.run(worker_module.purge_member_job({}, *jobs[0]))["status"] == "purged"

    # Simulate a completed pre-migration purge after C8 migration.
    session.expire_all()
    legacy = session.get(Consent, uuid.UUID(jobs[0][2]))
    assert legacy is not None
    legacy.purged_at = None
    legacy.legacy_unreconciled = True
    session.add(legacy)
    session.commit()

    # Rollout preflight must block while unresolved legacy row exists.
    gate = check_legacy_withdrawal_rollout(session, require_migrated=True)
    assert gate["status"] == "blocked"
    assert gate["blockers"]["legacy_unreconciled_rows"] == 1

    if mode == "legacy_inline":
        assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "b"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "d"}).json()["changed"] is True
    assert (
        client.post(
            f"{base}/pulse/responses",
            json={"satisfaction": 4, "learning": 4, "support": 4},
        ).status_code
        == 201
    )

    if mode == "legacy2":
        res = asyncio.run(worker_module.purge_member_job({}, jobs[0][0], jobs[0][1]))
        assert res["status"] == "skipped_ambiguous_legacy"
    elif mode == "legacy3":
        res = asyncio.run(worker_module.purge_member_job({}, *jobs[0]))
        assert res["status"] == "skipped_ambiguous_legacy"
    elif mode == "legacy_sweep":
        assert (
            run_retention(session, now=datetime.now(UTC) + timedelta(hours=25))["members_purged"]
            == 0
        )
    else:
        use_inline = True
        inline_resp = client.post(f"{base}/me/consents/a/withdraw").json()
        # With Option B durable legacy_unreconciled, the NEW ordinary withdrawal
        # executes cleanly WITHOUT touching the unresolved legacy sibling row.
        assert inline_resp["purge"] == "completed"
        session.expire_all()
        legacy_still = session.get(Consent, legacy.id)
        assert legacy_still is not None
        assert legacy_still.purged_at is None
        assert legacy_still.legacy_unreconciled is True
        return

    session.expire_all()
    pulse_count = len(
        session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all()
    )
    assert pulse_count == 1
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is True
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert len(audits) == 1
    legacy_after = session.get(Consent, legacy.id)
    assert legacy_after is not None and legacy_after.purged_at is None


@pytest.mark.parametrize("trigger", ["sweep", "worker", "inline"])
def test_f08_reconciled_legacy_history_allows_fresh_cycle2_exactly_once(
    client: TestClient,
    session: Session,
    engine: object,
    monkeypatch: pytest.MonkeyPatch,
    trigger: str,
) -> None:
    import asyncio
    import uuid

    from sqlalchemy.engine import Engine

    from app.ingestion.retention import (
        check_legacy_withdrawal_rollout,
        reconcile_legacy_withdrawal,
    )
    from app.models import PulseResponse

    assert isinstance(engine, Engine)
    slug = f"consent-f08-{trigger}"
    tenant, _repo = _seed_tenant(session, slug=slug)
    alice = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner", slug=slug)
    jobs: list[tuple[str, str, str]] = []
    use_inline = False

    async def capture_or_fail(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        jobs.append((tenant_id, member_id, withdrawn_consent_id))
        return not use_inline

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture_or_fail)
    monkeypatch.setattr(worker_module, "engine", engine)
    base = f"/api/v1/tenants/{slug}"

    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    assert asyncio.run(worker_module.purge_member_job({}, *jobs[0]))["status"] == "purged"

    # Simulate pre-migration unmarked row after C8 migration.
    session.expire_all()
    legacy = session.get(Consent, uuid.UUID(jobs[0][2]))
    assert legacy is not None
    legacy.purged_at = None
    legacy.legacy_unreconciled = True
    session.add(legacy)
    session.commit()

    # Blocked before reconciliation.
    assert check_legacy_withdrawal_rollout(session, require_migrated=True)["status"] == "blocked"

    # Explicit operator reconciliation with evidence_ref & operator_id.
    rec = reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=legacy.id,
        disposition="mark_purged",
        evidence_ref="TICKET-PRIV-177-001",
        operator_id="operator:dpo",
    )
    assert rec["status"] == "marked_purged"
    assert check_legacy_withdrawal_rollout(session, require_migrated=True)["status"] == "pass"

    # Replaying reconciled legacy job is now a clean no-op.
    assert (
        asyncio.run(worker_module.purge_member_job({}, *jobs[0]))["status"]
        == "skipped_already_purged"
    )

    # Fresh cycle-2 grant, scope b, Pulse, and withdrawal execute exactly once.
    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "b"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "d"}).json()["changed"] is True
    assert (
        client.post(
            f"{base}/pulse/responses",
            json={"satisfaction": 5, "learning": 4, "support": 5},
        ).status_code
        == 201
    )

    if trigger == "inline":
        use_inline = True
        assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "completed"
    else:
        assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
        if trigger == "worker":
            assert asyncio.run(worker_module.purge_member_job({}, *jobs[1]))["status"] == "purged"
        else:
            assert (
                run_retention(session, now=datetime.now(UTC) + timedelta(hours=25))[
                    "members_purged"
                ]
                == 1
            )
            assert (
                run_retention(session, now=datetime.now(UTC) + timedelta(hours=49))[
                    "members_purged"
                ]
                == 0
            )

    session.expire_all()
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 0
    )
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is False
    purge_audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    rec_audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "consent.purge_reconciled",
        )
    ).all()
    assert len(purge_audits) == 2
    assert len(rec_audits) == 1


@pytest.mark.parametrize("order", ["forward", "reverse"])
def test_f10_partial_reconciliation_isolates_three_legacy_rows(
    client: TestClient,
    session: Session,
    engine: object,
    monkeypatch: pytest.MonkeyPatch,
    order: str,
) -> None:
    import asyncio
    import uuid

    from sqlalchemy.engine import Engine

    from app.ingestion.retention import (
        check_legacy_withdrawal_rollout,
        reconcile_legacy_withdrawal,
    )
    from app.models import PulseResponse

    assert isinstance(engine, Engine)
    slug = f"consent-f10-{order}"
    tenant, _repo = _seed_tenant(session, slug=slug)
    _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner", slug=slug)
    jobs: list[tuple[str, str, str]] = []

    async def capture(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        jobs.append((tenant_id, member_id, withdrawn_consent_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture)
    monkeypatch.setattr(worker_module, "engine", engine)
    base = f"/api/v1/tenants/{slug}"

    # Create 3 historical completed withdrawals.
    for _ in range(3):
        assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
        assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
        assert asyncio.run(worker_module.purge_member_job({}, *jobs[-1]))["status"] == "purged"

    # Simulate C8 migration state for all 3 pre-migration rows.
    c_ids = [uuid.UUID(j[2]) for j in jobs]
    session.expire_all()
    for cid in c_ids:
        row = session.get(Consent, cid)
        assert row is not None
        row.purged_at = None
        row.legacy_unreconciled = True
        session.add(row)
    session.commit()

    # Fresh scope b and Pulse must survive partial reconciliation & replays.
    assert client.post(f"{base}/me/consents", json={"scope": "b"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "d"}).json()["changed"] is True
    assert (
        client.post(
            f"{base}/pulse/responses",
            json={"satisfaction": 4, "learning": 5, "support": 4},
        ).status_code
        == 201
    )

    seq = list(c_ids) if order == "forward" else list(reversed(c_ids))
    # Reconcile first row -> other 2 remain unresolved and blocked.
    r1 = reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=seq[0],
        disposition="mark_purged",
        evidence_ref="F10-EVID-1",
        operator_id="op:dpo",
    )
    assert r1["status"] == "marked_purged"
    gate1 = check_legacy_withdrawal_rollout(session, require_migrated=True)
    assert gate1["status"] == "blocked"
    assert gate1["blockers"]["legacy_unreconciled_rows"] == 2

    # Replaying unresolved sibling (3-arg & 2-arg) or running sweep MUST NOT delete data.
    assert (
        asyncio.run(worker_module.purge_member_job({}, str(tenant.id), jobs[0][1], str(seq[1])))[
            "status"
        ]
        == "skipped_ambiguous_legacy"
    )
    assert (
        asyncio.run(worker_module.purge_member_job({}, str(tenant.id), jobs[0][1]))["status"]
        == "skipped_ambiguous_legacy"
    )
    assert (
        run_retention(session, now=datetime.now(UTC) + timedelta(hours=25))["members_purged"] == 0
    )

    # Reconcile second row -> 1 remains unresolved and blocked.
    reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=seq[1],
        disposition="mark_purged",
        evidence_ref="F10-EVID-2",
        operator_id="op:dpo",
    )
    assert (
        check_legacy_withdrawal_rollout(session, require_migrated=True)["blockers"][
            "legacy_unreconciled_rows"
        ]
        == 1
    )
    assert (
        asyncio.run(worker_module.purge_member_job({}, str(tenant.id), jobs[0][1], str(seq[2])))[
            "status"
        ]
        == "skipped_ambiguous_legacy"
    )
    assert (
        run_retention(session, now=datetime.now(UTC) + timedelta(hours=49))["members_purged"] == 0
    )

    session.expire_all()
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 1
    )
    alice_id = uuid.UUID(jobs[0][1])
    assert has_active_consent(session, alice_id, SCOPE_CONTRIBUTION_MAP) is True

    # Reconcile final row -> preflight passes cleanly.
    reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=seq[2],
        disposition="mark_purged",
        evidence_ref="F10-EVID-3",
        operator_id="op:dpo",
    )
    assert check_legacy_withdrawal_rollout(session, require_migrated=True)["status"] == "pass"


def test_f11_mark_purged_succeeds_with_active_regrant_and_f12_restart_passes(
    client: TestClient,
    session: Session,
    engine: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import uuid

    from sqlalchemy.engine import Engine

    from app.consents import preflight
    from app.ingestion.retention import (
        check_legacy_withdrawal_rollout,
        reconcile_legacy_withdrawal,
    )
    from app.models import PulseResponse

    assert isinstance(engine, Engine)
    slug = "consent-f11-f12"
    tenant, _repo = _seed_tenant(session, slug=slug)
    alice = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner", slug=slug)
    jobs: list[tuple[str, str, str]] = []

    async def capture(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        jobs.append((tenant_id, member_id, withdrawn_consent_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture)
    monkeypatch.setattr(worker_module, "engine", engine)
    monkeypatch.setattr(preflight, "engine", engine)
    base = f"/api/v1/tenants/{slug}"

    # F11: historical withdrawal + active re-grant + scope b/c + Pulse.
    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    assert asyncio.run(worker_module.purge_member_job({}, *jobs[0]))["status"] == "purged"
    c1_id = uuid.UUID(jobs[0][2])
    session.expire_all()
    c1 = session.get(Consent, c1_id)
    assert c1 is not None
    orig_purged_at = c1.purged_at
    c1.purged_at = None
    c1.legacy_unreconciled = True
    session.add(c1)
    session.commit()

    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "b"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "c"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "d"}).json()["changed"] is True
    assert (
        client.post(
            f"{base}/pulse/responses",
            json={"satisfaction": 5, "learning": 5, "support": 5},
        ).status_code
        == 201
    )
    assert check_legacy_withdrawal_rollout(session, require_migrated=True)["status"] == "blocked"

    # Destructive execute_purge MUST remain blocked while re-granted.
    assert (
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=c1_id,
            disposition="execute_purge",
            evidence_ref="F11-EXEC",
            operator_id="op:dpo",
        )["status"]
        == "skipped_regranted"
    )
    # Evidence-backed mark_purged MUST succeed without touching active grants/Pulse.
    marked = reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=c1_id,
        disposition="mark_purged",
        evidence_ref="F11-MARK",
        operator_id="op:dpo",
        confirmed_purged_at=orig_purged_at,
    )
    assert marked["status"] == "marked_purged"
    # Repeat mark_purged is idempotent.
    assert (
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=c1_id,
            disposition="mark_purged",
            evidence_ref="F11-MARK",
            operator_id="op:dpo",
        )["status"]
        == "skipped_already_purged"
    )
    assert preflight.main(["--require-migrated"]) == 0
    session.expire_all()
    assert has_active_consent(session, alice.id, SCOPE_INGESTION) is True
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is True
    assert has_active_consent(session, alice.id, SCOPE_AI_SIGNAL) is True
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 1
    )

    # F12: Ordinary multiple post-migration pending rows MUST NOT block startup/restart.
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert preflight.main(["--require-migrated"]) == 0
    for j in jobs[1:]:
        assert asyncio.run(worker_module.purge_member_job({}, *j))["status"] == "skipped_regranted"
    assert preflight.main(["--require-migrated"]) == 0


@pytest.mark.parametrize("disposition", ["mark_purged", "execute_purge"])
def test_f13_reconcile_rejects_ordinary_pending_and_worker_completes_once(
    client: TestClient,
    session: Session,
    engine: object,
    monkeypatch: pytest.MonkeyPatch,
    disposition: str,
) -> None:
    import asyncio
    import uuid

    from sqlalchemy.engine import Engine

    from app.ingestion.retention import reconcile_legacy_withdrawal
    from app.models import PulseResponse

    assert isinstance(engine, Engine)
    slug = f"consent-f13-{disposition}"
    tenant, _repo = _seed_tenant(session, slug=slug)
    other_tenant = Tenant(slug=f"{slug}-other", name=f"{slug}-other")
    session.add(other_tenant)
    session.commit()
    alice = _seed_member(session, tenant, 9001, "alice")
    _login(client, 9001, "owner", slug=slug)
    jobs: list[tuple[str, str, str]] = []

    async def capture(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        jobs.append((tenant_id, member_id, withdrawn_consent_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture)
    monkeypatch.setattr(worker_module, "engine", engine)
    base = f"/api/v1/tenants/{slug}"

    # Active grant target must be rejected with zero mutation/audit.
    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "b"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "d"}).json()["changed"] is True
    assert (
        client.post(
            f"{base}/pulse/responses",
            json={"satisfaction": 4, "learning": 4, "support": 4},
        ).status_code
        == 201
    )
    active_a = session.exec(
        select(Consent).where(Consent.tenant_id == tenant.id, Consent.scope_item == SCOPE_INGESTION)
    ).one()
    scope_b = session.exec(
        select(Consent).where(
            Consent.tenant_id == tenant.id, Consent.scope_item == SCOPE_CONTRIBUTION_MAP
        )
    ).one()
    with pytest.raises(ValueError, match="active"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=active_a.id,
            disposition=disposition,
            evidence_ref="F13-ACT",
            operator_id="op:dpo",
        )
    with pytest.raises(ValueError, match="ingestion"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=scope_b.id,
            disposition=disposition,
            evidence_ref="F13-SCOPE",
            operator_id="op:dpo",
        )
    with pytest.raises(ValueError, match="not found"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=other_tenant.id,
            consent_id=active_a.id,
            disposition=disposition,
            evidence_ref="F13-TENANT",
            operator_id="op:dpo",
        )

    # Ordinary post-migration withdrawal must also be rejected cleanly.
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    cid = uuid.UUID(jobs[0][2])
    with pytest.raises(ValueError, match="non-legacy"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=cid,
            disposition=disposition,
            evidence_ref="F13-ORD",
            operator_id="op:dpo",
        )
    session.expire_all()
    row = session.get(Consent, cid)
    assert row is not None and row.purged_at is None and row.legacy_unreconciled is False
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 1
    )
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is True
    assert (
        session.exec(select(AuditLog).where(AuditLog.action == "consent.purge_reconciled")).all()
        == []
    )

    # The scheduled worker subsequently completes the ordinary withdrawal exactly once.
    assert asyncio.run(worker_module.purge_member_job({}, *jobs[0]))["status"] == "purged"
    session.expire_all()
    done = session.get(Consent, cid)
    assert done is not None and done.purged_at is not None
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 0
    )
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is False
    purge_audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert len(purge_audits) == 1


def test_f14_confirm_superseded_recovery_and_edge_cases(
    client: TestClient,
    session: Session,
    engine: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import uuid

    from sqlalchemy.engine import Engine

    from app.audit.service import AuditService
    from app.consents import preflight
    from app.ingestion.retention import (
        check_legacy_withdrawal_rollout,
        reconcile_legacy_withdrawal,
    )
    from app.models import PulseResponse

    assert isinstance(engine, Engine)
    slug = "consent-f14"
    tenant, _repo = _seed_tenant(session, slug=slug)
    other_tenant = Tenant(slug=f"{slug}-other", name=f"{slug}-other")
    session.add(other_tenant)
    session.commit()
    alice = _seed_member(session, tenant, 9001, "alice")
    bob = _seed_member(session, tenant, 9002, "bob")
    _login(client, 9001, "owner", slug=slug)
    jobs: list[tuple[str, str, str]] = []

    async def capture(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        jobs.append((tenant_id, member_id, withdrawn_consent_id))
        return True

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", capture)
    monkeypatch.setattr(worker_module, "engine", engine)
    monkeypatch.setattr(preflight, "engine", engine)
    base = f"/api/v1/tenants/{slug}"

    # Reproduce superseded withdrawal: grant -> withdraw -> re-grant -> worker skips.
    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "b"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "c"}).json()["changed"] is True
    assert client.post(f"{base}/me/consents", json={"scope": "d"}).json()["changed"] is True
    assert (
        client.post(
            f"{base}/pulse/responses",
            json={"satisfaction": 5, "learning": 4, "support": 5},
        ).status_code
        == 201
    )
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    assert client.post(f"{base}/me/consents", json={"scope": "a"}).json()["changed"] is True
    assert (
        asyncio.run(worker_module.purge_member_job({}, *jobs[0]))["status"] == "skipped_regranted"
    )

    c1_id = uuid.UUID(jobs[0][2])
    session.expire_all()
    c1 = session.get(Consent, c1_id)
    assert c1 is not None
    orig_withdrawn_at = c1.withdrawn_at
    c1.legacy_unreconciled = True
    session.add(c1)
    # Add an unresolved legacy sibling on bob so rollout must stay blocked until BOTH resolve.
    bob_legacy = Consent(
        tenant_id=tenant.id,
        member_id=bob.id,
        scope_item=SCOPE_INGESTION,
        consent_version=CONSENT_VERSION,
        withdrawn_at=orig_withdrawn_at,
        purged_at=None,
        legacy_unreconciled=True,
    )
    session.add(bob_legacy)
    session.commit()
    session.refresh(bob_legacy)

    assert preflight.main(["--require-migrated"]) == 2

    # Missing evidence_ref / operator_id / wrong tenant / no active re-grant (bob) rejected.
    with pytest.raises(ValueError, match="evidence_ref"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=c1_id,
            disposition="confirm_superseded",
            evidence_ref="",
            operator_id="op:dpo",
        )
    with pytest.raises(ValueError, match="operator_id"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=c1_id,
            disposition="confirm_superseded",
            evidence_ref="E1",
            operator_id=" ",
        )
    with pytest.raises(ValueError, match="not found"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=other_tenant.id,
            consent_id=c1_id,
            disposition="confirm_superseded",
            evidence_ref="E1",
            operator_id="op:dpo",
        )
    with pytest.raises(ValueError, match="active ingestion re-grant"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=bob_legacy.id,
            disposition="confirm_superseded",
            evidence_ref="E1",
            operator_id="op:dpo",
        )

    # Audit failure rolls back confirm_superseded completely.
    orig_append = AuditService.append

    def boom(self: AuditService, *args: object, **kwargs: object) -> object:
        if kwargs.get("action") == "consent.purge_reconciled":
            raise RuntimeError("superseded audit boom")
        return orig_append(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(AuditService, "append", boom)
    with pytest.raises(RuntimeError, match="superseded audit boom"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=c1_id,
            disposition="confirm_superseded",
            evidence_ref="F14-EVID",
            operator_id="op:dpo",
        )
    monkeypatch.setattr(AuditService, "append", orig_append)
    session.expire_all()
    still_leg = session.get(Consent, c1_id)
    assert (
        still_leg is not None
        and still_leg.legacy_unreconciled is True
        and still_leg.purged_at is None
    )

    # Successful confirm_superseded preserves withdrawn_at, purged_at=NULL, active grants, Pulse, bob's row.
    res = reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=c1_id,
        disposition="confirm_superseded",
        evidence_ref="F14-EVID",
        operator_id="op:dpo",
    )
    assert res["status"] == "confirmed_superseded"
    # Retry is safely idempotent even with a different evidence_ref.
    retry = reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=c1_id,
        disposition="confirm_superseded",
        evidence_ref="F14-EVID-RETRY",
        operator_id="op:dpo2",
    )
    assert retry["status"] == "skipped_already_confirmed"
    session.expire_all()
    c1_after = session.get(Consent, c1_id)
    assert c1_after is not None
    assert c1_after.withdrawn_at == orig_withdrawn_at
    assert c1_after.purged_at is None
    assert c1_after.legacy_unreconciled is False
    assert has_active_consent(session, alice.id, SCOPE_INGESTION) is True
    assert has_active_consent(session, alice.id, SCOPE_CONTRIBUTION_MAP) is True
    assert has_active_consent(session, alice.id, SCOPE_AI_SIGNAL) is True
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 1
    )
    assert (
        len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.action == "consent.purge_reconciled",
                    AuditLog.resource == f"consent:{c1_id}",
                )
            ).all()
        )
        == 1
    )
    # Bob's unresolved legacy sibling keeps preflight blocked!
    gate_bob = check_legacy_withdrawal_rollout(session, require_migrated=True)
    assert gate_bob["status"] == "blocked"
    assert gate_bob["blockers"]["legacy_unreconciled_rows"] == 1
    # Replaying old c1 worker job while re-grant is active skips cleanly.
    assert (
        asyncio.run(worker_module.purge_member_job({}, *jobs[0]))["status"] == "skipped_regranted"
    )

    # Subsequent withdrawal of active grant with queue loss: sweep purges once and leaves bob untouched.
    assert client.post(f"{base}/me/consents/a/withdraw").json()["purge"] == "scheduled"
    assert (
        run_retention(session, now=datetime.now(UTC) + timedelta(hours=25))["members_purged"] == 1
    )
    assert (
        run_retention(session, now=datetime.now(UTC) + timedelta(hours=49))["members_purged"] == 0
    )
    session.expire_all()
    c1_done = session.get(Consent, c1_id)
    c2_done = session.get(Consent, uuid.UUID(jobs[1][2]))
    assert c1_done is not None and c1_done.purged_at is not None
    assert c2_done is not None and c2_done.purged_at is not None
    bob_still = session.get(Consent, bob_legacy.id)
    assert (
        bob_still is not None
        and bob_still.legacy_unreconciled is True
        and bob_still.purged_at is None
    )
    assert (
        len(session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all())
        == 0
    )
    assert (
        len(
            session.exec(
                select(AuditLog).where(
                    AuditLog.tenant_id == tenant.id,
                    AuditLog.action == "member.personal_data_purged",
                )
            ).all()
        )
        == 1
    )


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

    async def failing_enqueue(tenant_id: str, member_id: str, withdrawn_consent_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.consents.enqueue_member_purge", failing_enqueue)
    _login(client, 9001, "owner", slug="consent-ingest-pulse")
    body = client.post("/api/v1/tenants/consent-ingest-pulse/me/consents/ingestion/withdraw").json()
    assert body["scope"] == SCOPE_INGESTION
    assert body["purge"] == "completed"
    assert session.exec(select(PulseResponse)).all() == []


def test_has_active_consent_respects_tenant_id_filter(session: Session) -> None:
    from app.consents.service import grant_consent, has_active_consent

    tenant_a, _ = _seed_tenant(session, slug="consent-tenant-a")
    tenant_b = Tenant(slug="consent-tenant-b", name="Tenant B")
    session.add(tenant_b)
    session.commit()
    alice = _seed_member(session, tenant_a, 9101, "alice")
    grant_consent(session, tenant_a.id, alice.id, SCOPE_PULSE)
    session.commit()

    assert has_active_consent(session, alice.id, SCOPE_PULSE, tenant_id=tenant_a.id) is True
    assert has_active_consent(session, alice.id, SCOPE_PULSE, tenant_id=tenant_b.id) is False
