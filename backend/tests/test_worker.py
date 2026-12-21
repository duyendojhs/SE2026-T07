"""Webhook worker: core processing, enqueue path, inline fallback (#38)."""

import asyncio
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app import worker as worker_module
from app.core.config import settings
from app.ingestion.processor import process_raw_event
from app.models import (
    AuditLog,
    Finding,
    Installation,
    Issue,
    PullRequest,
    RawEvent,
    Repository,
    Tenant,
)


def _seed(session: Session, slug: str = "worker-test") -> tuple[Tenant, Repository]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    installation = Installation(
        tenant_id=tenant.id, installation_id=777, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=888,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    return tenant, repo


def _issue_payload(**overrides: object) -> dict:
    payload = {
        "id": 4001,
        "number": 9,
        "title": "Worker issue",
        "state": "open",
        "user": {"login": "alice"},
        "assignees": [],
        "labels": [{"name": "bug"}],
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-02T00:00:00Z",
        "closed_at": None,
    }
    payload.update(overrides)
    return payload


def _pr_payload(**overrides: object) -> dict:
    payload = {
        "id": 4002,
        "number": 10,
        "title": "Worker PR",
        "state": "open",
        "user": {"login": "alice"},
        "base": {"ref": "main"},
        "head": {"ref": "fix/worker", "sha": "e" * 40},
        "created_at": "2026-10-01T00:00:00Z",
        "updated_at": "2026-10-02T00:00:00Z",
    }
    payload.update(overrides)
    return payload


def _raw_event(
    tenant_id: object, repo_id: object, event_type: str, payload: dict, delivery: str
) -> RawEvent:
    return RawEvent(
        tenant_id=tenant_id,  # type: ignore[arg-type]
        repo_id=repo_id,  # type: ignore[arg-type]
        delivery_id=delivery,
        event_type=event_type,
        payload_json=payload,
        payload_hash="x" * 64,
    )


def test_process_issues_event_upserts_and_marks_processed(session: Session) -> None:
    tenant, repo = _seed(session)
    event = _raw_event(
        tenant.id, repo.id, "issues", {"issue": _issue_payload()}, "d-issues"
    )
    session.add(event)
    session.commit()

    result = process_raw_event(session, event)
    session.commit()

    assert result == "issue_upserted"
    assert event.processed_at is not None
    rows = session.exec(select(Issue)).all()
    assert len(rows) == 1
    assert rows[0].github_id == 4001

    # Re-processing is an idempotent upsert, not a duplicate row.
    assert process_raw_event(session, event) == "issue_upserted"
    session.commit()
    assert len(session.exec(select(Issue)).all()) == 1


def test_process_pull_request_event_upserts(session: Session) -> None:
    tenant, repo = _seed(session)
    event = _raw_event(
        tenant.id, repo.id, "pull_request", {"pull_request": _pr_payload()}, "d-pr"
    )
    session.add(event)
    session.commit()

    assert process_raw_event(session, event) == "pull_request_upserted"
    session.commit()
    rows = session.exec(select(PullRequest)).all()
    assert len(rows) == 1
    assert rows[0].ai_signal is False


def test_process_pr_inside_issues_event_skips_issue_row(session: Session) -> None:
    tenant, repo = _seed(session)
    payload = _issue_payload(pull_request={"url": "https://example.invalid/pr/10"})
    event = _raw_event(tenant.id, repo.id, "issues", {"issue": payload}, "d-pr-in-issues")
    session.add(event)
    session.commit()

    assert process_raw_event(session, event) == "pull_request_in_issues_skipped"
    session.commit()
    assert session.exec(select(Issue)).all() == []


def test_process_event_without_repo_is_skipped(session: Session) -> None:
    tenant, _repo = _seed(session)
    event = _raw_event(tenant.id, None, "issues", {"issue": _issue_payload()}, "d-norepo")
    session.add(event)
    session.commit()

    assert process_raw_event(session, event) == "skipped_no_repo"
    session.commit()
    assert event.processed_at is not None
    assert session.exec(select(Issue)).all() == []


def _signature(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _post_issue_event(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, delivery: str
) -> None:
    body = json.dumps(
        {
            "action": "opened",
            "installation": {"id": 777},
            "repository": {"id": 888, "full_name": "duyendojhs/SE2026-T07"},
            "issue": _issue_payload(),
        }
    ).encode()
    secret = "worker-test-secret"
    monkeypatch.setattr(settings, "github_webhook_secret", secret)
    response = client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery,
            "X-Hub-Signature-256": _signature(body, secret),
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}


def test_webhook_enqueue_success_defers_processing(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tenant, _repo = _seed(session, slug="worker-enqueue")
    queued: list[str] = []

    async def fake_enqueue(delivery_id: str) -> bool:
        queued.append(delivery_id)
        return True

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", fake_enqueue)
    _post_issue_event(client, monkeypatch, "delivery-enqueue")

    assert queued == ["delivery-enqueue"]
    events = session.exec(select(RawEvent)).all()
    assert len(events) == 1
    assert events[0].processed_at is None
    assert session.exec(select(Issue)).all() == []


def test_webhook_enqueue_failure_falls_back_inline(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(session, slug="worker-fallback")

    async def failing_enqueue(delivery_id: str) -> bool:
        return False

    monkeypatch.setattr("app.api.webhooks.enqueue_webhook_event", failing_enqueue)
    _post_issue_event(client, monkeypatch, "delivery-fallback")

    events = session.exec(select(RawEvent)).all()
    assert len(events) == 1
    assert events[0].processed_at is not None
    rows = session.exec(select(Issue)).all()
    assert len(rows) == 1
    assert rows[0].github_id == 4001
    # Inline fallback also refreshes findings and records the rule audit.
    audits = session.exec(select(AuditLog).where(AuditLog.action == "rules.evaluated")).all()
    assert len(audits) == 1
    assert session.exec(select(Finding)).all()


def _pending_event(session: Session, tenant: Tenant, repo: Repository, delivery: str) -> None:
    event = _raw_event(
        tenant.id, repo.id, "issues", {"issue": _issue_payload()}, delivery
    )
    session.add(event)
    session.commit()


def test_worker_process_event_schedules_debounced_rules(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed(session, slug="worker-rules-schedule")
    _pending_event(session, tenant, repo, "delivery-rules-schedule")
    scheduled: list[tuple[str, int]] = []

    async def fake_enqueue(tenant_id: str, *, defer_seconds: int = 30) -> bool:
        scheduled.append((tenant_id, defer_seconds))
        return True

    monkeypatch.setattr(worker_module, "engine", engine)
    monkeypatch.setattr(worker_module, "enqueue_tenant_rules", fake_enqueue)
    result = asyncio.run(worker_module.process_webhook_event({}, "delivery-rules-schedule"))

    assert result == "issue_upserted"
    assert scheduled == [(str(tenant.id), 30)]
    # Scheduling succeeded so rules are left to the debounced job.
    assert session.exec(select(Finding)).all() == []


def test_worker_process_event_runs_rules_inline_when_schedule_fails(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed(session, slug="worker-rules-inline")
    _pending_event(session, tenant, repo, "delivery-rules-inline")

    async def failing_enqueue(tenant_id: str, *, defer_seconds: int = 30) -> bool:
        return False

    monkeypatch.setattr(worker_module, "engine", engine)
    monkeypatch.setattr(worker_module, "enqueue_tenant_rules", failing_enqueue)
    asyncio.run(worker_module.process_webhook_event({}, "delivery-rules-inline"))

    findings = session.exec(select(Finding).where(Finding.tenant_id == tenant.id)).all()
    assert {row.rule_id for row in findings} >= {"stale_issue"}
    audits = session.exec(select(AuditLog).where(AuditLog.action == "rules.evaluated")).all()
    assert len(audits) == 1


def test_worker_evaluate_tenant_rules_job_persists_findings(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenant, repo = _seed(session, slug="worker-rules-job")
    stale = _issue_payload(created_at="2026-10-01T00:00:00Z", updated_at="2026-10-02T00:00:00Z")
    event = _raw_event(tenant.id, repo.id, "issues", {"issue": stale}, "delivery-rules-job")
    session.add(event)
    session.commit()
    process_raw_event(session, event)
    session.commit()

    monkeypatch.setattr(worker_module, "engine", engine)
    payload = asyncio.run(worker_module.evaluate_tenant_rules({}, str(tenant.id)))

    assert payload["tenant_id"] == str(tenant.id)
    assert payload["created"] >= 1
    assert payload["triggered"] == payload["created"]
    findings = session.exec(select(Finding).where(Finding.tenant_id == tenant.id)).all()
    assert any(row.rule_id == "stale_issue" for row in findings)


def test_worker_rules_cron_and_functions_registered() -> None:
    assert worker_module.evaluate_tenant_rules in worker_module.WorkerSettings.functions
    assert worker_module.purge_member_job in worker_module.WorkerSettings.functions
    cron_targets = {
        getattr(job, "coroutine", None) for job in worker_module.WorkerSettings.cron_jobs
    }
    assert worker_module.run_rules_sweep in cron_targets
    assert worker_module.run_retention_job in cron_targets


def test_worker_purge_member_job_anonymizes_member(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models import Consent, Member

    tenant, _repo = _seed(session, slug="worker-purge")
    member = Member(tenant_id=tenant.id, github_id=9101, login="alice", role="member")
    session.add(member)
    session.commit()
    session.refresh(member)
    withdrawn = Consent(
        tenant_id=tenant.id,
        member_id=member.id,
        scope_item="ingestion",
        consent_version=1,
        withdrawn_at=member.created_at,
    )
    session.add(withdrawn)
    session.commit()
    session.refresh(withdrawn)

    monkeypatch.setattr(worker_module, "engine", engine)
    payload = asyncio.run(
        worker_module.purge_member_job(
            {}, str(tenant.id), str(member.id), str(withdrawn.id)
        )
    )
    assert payload["status"] == "purged"
    session.expire_all()
    refreshed = session.get(Member, member.id)
    assert refreshed is not None and refreshed.login.startswith("withdrawn-")
    # Duplicate/retry of the same job is idempotent and writes no second audit row.
    retry = asyncio.run(
        worker_module.purge_member_job(
            {}, str(tenant.id), str(member.id), str(withdrawn.id)
        )
    )
    assert retry["status"] == "skipped_already_purged"
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert len(audits) == 1
    # Unknown member is a no-op result, not an exception.
    missing = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), "00000000-0000-0000-0000-000000000000")
    )
    assert missing == {"status": "not_found"}


def test_worker_purge_member_job_skips_wrong_tenant_and_missing_withdrawal(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models import Consent, Member

    tenant_a, _repo_a = _seed(session, slug="worker-purge-a")
    tenant_b = Tenant(slug="worker-purge-b", name="worker-purge-b")
    session.add(tenant_b)
    session.commit()
    alice = Member(tenant_id=tenant_a.id, github_id=9102, login="alice", role="member")
    session.add(alice)
    session.commit()
    session.refresh(alice)

    monkeypatch.setattr(worker_module, "engine", engine)
    # Wrong tenant cannot purge alice.
    wrong_tenant = asyncio.run(
        worker_module.purge_member_job({}, str(tenant_b.id), str(alice.id))
    )
    assert wrong_tenant == {"status": "not_found"}
    # No consent history does not trigger a purge via the worker job.
    no_history = asyncio.run(
        worker_module.purge_member_job({}, str(tenant_a.id), str(alice.id))
    )
    assert no_history["status"] == "skipped_stale"
    # Malformed consent id is safely treated as stale.
    bad_id = asyncio.run(
        worker_module.purge_member_job({}, str(tenant_a.id), str(alice.id), "not-a-uuid")
    )
    assert bad_id["status"] == "skipped_stale"
    # Unrelated scope withdrawal does not satisfy ingestion purge.
    unrelated = Consent(
        tenant_id=tenant_a.id,
        member_id=alice.id,
        scope_item="contribution_map",
        consent_version=1,
        withdrawn_at=alice.created_at,
    )
    session.add(unrelated)
    session.commit()
    session.refresh(unrelated)
    wrong_scope = asyncio.run(
        worker_module.purge_member_job({}, str(tenant_a.id), str(alice.id))
    )
    assert wrong_scope["status"] == "skipped_stale"
    # Even when alice IS withdrawn on ingestion, a valid non-matching consent UUID is stale.
    session.add(
        Consent(
            tenant_id=tenant_a.id,
            member_id=alice.id,
            scope_item="ingestion",
            consent_version=1,
            withdrawn_at=alice.created_at,
        )
    )
    session.commit()
    mismatched_uuid = asyncio.run(
        worker_module.purge_member_job(
            {}, str(tenant_a.id), str(alice.id), str(unrelated.id)
        )
    )
    assert mismatched_uuid["status"] == "skipped_stale"
    session.expire_all()
    still = session.get(Member, alice.id)
    assert still is not None and still.login == "alice" and still.active is True


def test_cycle2_purge_without_relogin_cleans_new_pulse_and_consents(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import date

    from app.api.pulse import respondent_key_for
    from app.consents.service import grant_consent, withdraw_consent
    from app.models import Consent, Member, PulseResponse

    tenant, _repo = _seed(session, slug="worker-purge-cycle2")
    alice = Member(tenant_id=tenant.id, github_id=9103, login="alice", role="member")
    session.add(alice)
    session.commit()
    session.refresh(alice)

    monkeypatch.setattr(worker_module, "engine", engine)
    c1, _ = grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()
    first = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id), str(c1.id))
    )
    assert first["status"] == "purged"

    # Re-grant ingestion without logging back in, submit pulse, grant scope b, withdraw again.
    c2, _ = grant_consent(session, tenant.id, alice.id, "ingestion")
    grant_consent(session, tenant.id, alice.id, "contribution_map")
    session.add(
        PulseResponse(
            tenant_id=tenant.id,
            week_start=date(2026, 12, 7),
            respondent_key=respondent_key_for(alice.id, date(2026, 12, 7)),
            satisfaction=4,
            learning=4,
            support=4,
        )
    )
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    second = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id), str(c2.id))
    )
    assert second["status"] == "purged"
    assert second["pulse_deleted"] == 1
    assert second["consents_withdrawn"] == 1
    retry = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id), str(c2.id))
    )
    assert retry["status"] == "skipped_already_purged"
    session.expire_all()
    assert session.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all() == []
    active_b = session.exec(
        select(Consent).where(
            Consent.tenant_id == tenant.id,
            Consent.member_id == alice.id,
            Consent.scope_item == "contribution_map",
            Consent.withdrawn_at == None,
        )
    ).all()
    assert active_b == []


def test_legacy_two_arg_job_rejects_ambiguous_pending_and_skips_completed(
    session: Session, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import timedelta

    from app.consents.service import grant_consent, withdraw_consent
    from app.models import Consent, Member

    tenant, _repo = _seed(session, slug="worker-legacy-2arg")
    alice = Member(tenant_id=tenant.id, github_id=9104, login="alice", role="member")
    session.add(alice)
    session.commit()
    session.refresh(alice)

    monkeypatch.setattr(worker_module, "engine", engine)
    # Two pending withdrawn rows without a target UUID -> ambiguous no-op.
    c1, _ = grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    c2 = Consent(
        tenant_id=tenant.id,
        member_id=alice.id,
        scope_item="ingestion",
        consent_version=1,
        granted_at=c1.granted_at + timedelta(seconds=1),
        withdrawn_at=c1.granted_at + timedelta(seconds=2),
    )
    session.add(c2)
    session.commit()
    session.refresh(c2)

    ambiguous = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id))
    )
    assert ambiguous["status"] == "skipped_ambiguous"
    session.expire_all()
    assert session.get(Member, alice.id).login == "alice"  # type: ignore[union-attr]

    # Targeted 3-arg job resolves both pending rows atomically.
    resolved = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id), str(c2.id))
    )
    assert resolved["status"] == "purged"
    session.expire_all()
    assert session.get(Consent, c1.id).purged_at is not None  # type: ignore[union-attr]
    assert session.get(Consent, c2.id).purged_at is not None  # type: ignore[union-attr]

    # Subsequent legacy 2-arg job sees all rows completed -> no-op.
    completed = asyncio.run(
        worker_module.purge_member_job({}, str(tenant.id), str(alice.id))
    )
    assert completed["status"] == "skipped_already_purged"


def test_ambiguous_legacy_withdrawal_is_preserved_and_inventoried_without_pii(
    session: Session,
) -> None:
    from app.ingestion.retention import (
        inventory_ingestion_withdrawals,
        run_retention,
    )
    from app.models import Consent, Member

    tenant, _repo = _seed(session, slug="worker-legacy-inventory")
    alice = Member(
        tenant_id=tenant.id,
        github_id=9105,
        login="legacy-alice",
        display_name="Legacy Alice",
        active=False,
    )
    session.add(alice)
    session.commit()
    session.refresh(alice)
    legacy = Consent(
        tenant_id=tenant.id,
        member_id=alice.id,
        scope_item="ingestion",
        consent_version=1,
        withdrawn_at=alice.created_at,
        purged_at=None,
        legacy_unreconciled=True,
    )
    session.add(legacy)
    session.commit()

    report = inventory_ingestion_withdrawals(session)
    assert all(isinstance(v, int) for v in report.values())
    assert report["total_ingestion_withdrawn"] == 1
    assert report["pending_unpurged"] == 1
    assert report["ambiguous_inactive_or_unverified"] == 1
    assert "legacy-alice" not in str(report)
    assert str(alice.id) not in str(report)

    # Automatic sweep must NOT destructively purge or guess purged_at.
    counts = run_retention(session)
    assert counts["members_purged"] == 0
    session.expire_all()
    assert session.get(Consent, legacy.id).purged_at is None  # type: ignore[union-attr]
    assert session.get(Member, alice.id).login == "legacy-alice"  # type: ignore[union-attr]


def test_invalid_consent_state_fails_closed(session: Session) -> None:
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    from app.consents.service import (
        InvalidConsentStateError,
        ingestion_authorization_state,
    )
    from app.models import Member, utcnow

    tenant, _repo = _seed(session, slug="worker-invalid-consent")
    alice = Member(tenant_id=tenant.id, github_id=9106, login="alice", role="member")
    session.add(alice)
    session.commit()
    session.refresh(alice)

    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "INSERT INTO consents "
                "(id, tenant_id, member_id, scope_item, consent_version, granted_at, withdrawn_at, purged_at) "
                "VALUES (:id, :tid, :mid, 'ingestion', 1, :ts, NULL, :ts)"
            ),
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "tid": str(tenant.id),
                "mid": str(alice.id),
                "ts": utcnow().isoformat(),
            },
        )
        session.flush()
    session.rollback()

    # In-memory invalid row also fails closed in the service classifier.
    session.expire_all()
    from app.models import Consent

    bad = Consent(
        tenant_id=tenant.id,
        member_id=alice.id,
        scope_item="ingestion",
        consent_version=1,
        withdrawn_at=None,
        purged_at=utcnow(),
    )
    with pytest.MonkeyPatch.context() as mp:
        class _FakeResult:
            def all(self) -> list[Consent]:
                return [bad]

        mp.setattr(session, "exec", lambda *_a, **_kw: _FakeResult())
        with pytest.raises(InvalidConsentStateError):
            ingestion_authorization_state(session, tenant.id, alice.id)


def test_f09_pre_upgrade_inventory_and_blind_spot_and_reconcile_execute(
    session: Session,
) -> None:
    from datetime import timedelta

    from sqlalchemy import Column, MetaData, Table
    from sqlmodel import create_engine

    from app.ingestion.retention import (
        check_legacy_withdrawal_rollout,
        inventory_ingestion_withdrawals,
        reconcile_legacy_withdrawal,
    )
    from app.models import Consent, Member

    # 1. Pre-upgrade schema WITHOUT purged_at or legacy_unreconciled must run cleanly.
    db = create_engine("sqlite://")
    meta = MetaData()
    Table(
        "consents",
        meta,
        *[
            Column(c.name, c.type)
            for c in Consent.__table__.columns
            if c.name not in {"purged_at", "legacy_unreconciled"}
        ],
    )
    meta.create_all(db)
    with Session(db) as pre_session:
        inv_pre = inventory_ingestion_withdrawals(pre_session)
        assert inv_pre["schema_has_purged_at"] == 0
        assert inv_pre["schema_has_legacy_unreconciled"] == 0
        assert inv_pre["total_ingestion_withdrawn"] == 0
        gate_pre = check_legacy_withdrawal_rollout(pre_session, require_migrated=True)
        assert gate_pre["status"] == "blocked"
        assert gate_pre["blockers"] == {
            "missing_purged_at_column": 1,
            "missing_legacy_unreconciled_column": 1,
        }
        assert check_legacy_withdrawal_rollout(pre_session)["status"] == "pass"

    # 1b. Intermediate C4 schema (purged_at only) also works cleanly.
    db_c4 = create_engine("sqlite://")
    meta_c4 = MetaData()
    Table(
        "consents",
        meta_c4,
        *[
            Column(c.name, c.type)
            for c in Consent.__table__.columns
            if c.name != "legacy_unreconciled"
        ],
    )
    meta_c4.create_all(db_c4)
    with Session(db_c4) as c4_session:
        inv_c4 = inventory_ingestion_withdrawals(c4_session)
        assert inv_c4["schema_has_purged_at"] == 1
        assert inv_c4["schema_has_legacy_unreconciled"] == 0
        gate_c4 = check_legacy_withdrawal_rollout(c4_session, require_migrated=True)
        assert gate_c4["status"] == "blocked"
        assert gate_c4["blockers"] == {"missing_legacy_unreconciled_column": 1}

    # 2. Blind-spot fix: inactive member with 1 completed + 1 pending row is bucketed.
    tenant, _repo = _seed(session, slug="worker-f09-blindspot")
    alice = Member(tenant_id=tenant.id, github_id=9107, login="alice", active=False)
    bob = Member(tenant_id=tenant.id, github_id=9108, login="bob-legacy", active=False)
    session.add_all([alice, bob])
    session.commit()
    session.refresh(alice)
    session.refresh(bob)

    c_done = Consent(
        tenant_id=tenant.id,
        member_id=alice.id,
        scope_item="ingestion",
        consent_version=1,
        withdrawn_at=alice.created_at,
        purged_at=alice.created_at + timedelta(seconds=1),
    )
    c_pend = Consent(
        tenant_id=tenant.id,
        member_id=alice.id,
        scope_item="ingestion",
        consent_version=1,
        granted_at=alice.created_at + timedelta(seconds=2),
        withdrawn_at=alice.created_at + timedelta(seconds=3),
        purged_at=None,
    )
    c_legacy = Consent(
        tenant_id=tenant.id,
        member_id=bob.id,
        scope_item="ingestion",
        consent_version=1,
        withdrawn_at=bob.created_at,
        purged_at=None,
        legacy_unreconciled=True,
    )
    session.add_all([c_done, c_pend, c_legacy])
    session.commit()
    session.refresh(c_legacy)

    inv = inventory_ingestion_withdrawals(session)
    assert inv["schema_has_purged_at"] == 1
    assert inv["inactive_member_pending_with_prior_completed_gen"] == 1
    assert inv["ambiguous_inactive_or_unverified"] == 1
    assert "bob-legacy" not in str(inv) and str(bob.id) not in str(inv)

    # 3. Validation & explicit operator execute_purge reconciliation path.
    with pytest.raises(ValueError, match="evidence_ref"):
        reconcile_legacy_withdrawal(
            session,
            tenant_id=tenant.id,
            consent_id=c_legacy.id,
            disposition="mark_purged",
            evidence_ref="  ",
            operator_id="op:dpo",
        )
    executed = reconcile_legacy_withdrawal(
        session,
        tenant_id=tenant.id,
        consent_id=c_legacy.id,
        disposition="execute_purge",
        evidence_ref="TICKET-PRIV-177-002",
        operator_id="op:dpo",
    )
    assert executed["status"] == "purged"
    session.expire_all()
    assert session.get(Consent, c_legacy.id).purged_at is not None  # type: ignore[union-attr]
    assert session.get(Member, bob.id).login.startswith("withdrawn-")  # type: ignore[union-attr]
    # F08-01: privileged execute_purge reconciliation must append consent.purge_reconciled audit.
    rec_audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "consent.purge_reconciled",
            AuditLog.resource == f"consent:{c_legacy.id}",
        )
    ).all()
    assert len(rec_audits) == 1

    # F09-01: an active re-grant must NOT mask an unresolved legacy withdrawal in preflight.
    carol = Member(tenant_id=tenant.id, github_id=9110, login="carol-legacy", active=False)
    session.add(carol)
    session.commit()
    session.refresh(carol)
    session.add_all(
        [
            Consent(
                tenant_id=tenant.id,
                member_id=carol.id,
                scope_item="ingestion",
                consent_version=1,
                withdrawn_at=carol.created_at,
                purged_at=None,
                legacy_unreconciled=True,
            ),
            Consent(
                tenant_id=tenant.id,
                member_id=carol.id,
                scope_item="ingestion",
                consent_version=1,
                granted_at=carol.created_at + timedelta(seconds=1),
                withdrawn_at=None,
                purged_at=None,
                legacy_unreconciled=False,
            ),
        ]
    )
    session.commit()
    gate_masked = check_legacy_withdrawal_rollout(session, require_migrated=True)
    assert gate_masked["status"] == "blocked"
    assert gate_masked["counts"]["with_active_regrant"] == 1
    assert gate_masked["blockers"]["legacy_unreconciled_rows"] == 1


def test_preflight_cli_exit_codes(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.consents import preflight
    from app.models import Consent, Member

    monkeypatch.setattr(preflight, "engine", engine)
    # Empty DB passes.
    assert preflight.main(["--require-migrated"]) == 0
    assert '"status": "pass"' in capsys.readouterr().out

    # Ambiguous legacy row blocks activation with exit code 2.
    with Session(engine) as s:
        tenant, _repo = _seed(s, slug="cli-blocked")
        m = Member(tenant_id=tenant.id, github_id=9109, login="cli-bob", active=False)
        s.add(m)
        s.commit()
        s.refresh(m)
        s.add(
            Consent(
                tenant_id=tenant.id,
                member_id=m.id,
                scope_item="ingestion",
                consent_version=1,
                withdrawn_at=m.created_at,
                purged_at=None,
                legacy_unreconciled=True,
            )
        )
        s.commit()
    assert preflight.main(["--require-migrated"]) == 2
    out = capsys.readouterr().out
    assert '"status": "blocked"' in out
    assert "cli-bob" not in out


def test_enqueue_member_purge_uses_consent_generation_job_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.ingestion import queue as queue_module

    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class FakePool:
        async def enqueue_job(self, *args: object, **kwargs: object) -> object:
            calls.append((args, kwargs))
            return object()

        async def close(self) -> None:
            pass

    async def fake_create_pool(*args: object, **kwargs: object) -> FakePool:
        return FakePool()

    monkeypatch.setattr(queue_module, "create_pool", fake_create_pool)
    ok = asyncio.run(queue_module.enqueue_member_purge("t1", "m1", "c1"))
    ok2 = asyncio.run(queue_module.enqueue_member_purge("t1", "m1", "c2"))
    assert ok is True and ok2 is True
    assert calls[0] == (
        ("purge_member_job", "t1", "m1", "c1"),
        {"_job_id": "purge:t1:m1:c1"},
    )
    assert calls[1] == (
        ("purge_member_job", "t1", "m1", "c2"),
        {"_job_id": "purge:t1:m1:c2"},
    )
