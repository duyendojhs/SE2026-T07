"""Retention rules and member purge (#70)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.audit.service import AuditService
from app.consents.service import InvalidConsentStateError, grant_consent, withdraw_consent
from app.ingestion import retention as retention_mod
from app.ingestion.retention import (
    execute_member_purge,
    purge_member_personal_data,
    run_retention,
)
from app.models import (
    AuditLog,
    Consent,
    Finding,
    Installation,
    Issue,
    Member,
    MetricDaily,
    PulseResponse,
    RawEvent,
    Repository,
    Summary,
    Tenant,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _seed(session: Session, slug: str) -> tuple[Tenant, Repository, Member]:
    tenant = Tenant(slug=slug, name=slug)
    session.add(tenant)
    session.commit()
    member = Member(tenant_id=tenant.id, github_id=9202, login="alice-member")
    other = Member(tenant_id=tenant.id, github_id=9203, login="bob-member")
    session.add_all([member, other])
    installation = Installation(
        tenant_id=tenant.id, installation_id=779, account_login="duyendojhs"
    )
    session.add(installation)
    session.commit()
    repo = Repository(
        tenant_id=tenant.id,
        installation_id=installation.id,
        github_id=890,
        full_name="duyendojhs/SE2026-T07",
    )
    session.add(repo)
    session.commit()
    session.refresh(member)
    return tenant, repo, member


def _finding(tenant_id: uuid.UUID, repo_id: uuid.UUID, key: str, detected: datetime, deleted: datetime | None = None) -> Finding:
    return Finding(
        tenant_id=tenant_id,
        repo_id=repo_id,
        rule_id="stale_pr",
        severity="warning",
        confidence="high",
        title=f"Finding {key}",
        dedupe_key=f"retention-{key}",
        detected_at=detected,
        deleted_at=deleted,
    )


def _issue(tenant_id: uuid.UUID, repo_id: uuid.UUID, github_id: int, created: datetime, author: str | None) -> Issue:
    return Issue(
        tenant_id=tenant_id,
        repo_id=repo_id,
        github_id=github_id,
        number=github_id % 100000,
        title=f"Issue {github_id}",
        state="open",
        author_login=author,
        created_at=created,
        updated_at=created,
    )


def test_run_retention_applies_every_rule_once(session: Session) -> None:
    tenant, repo, _member = _seed(session, "retention-test")
    old = NOW - timedelta(days=400)
    session.add_all([
        RawEvent(tenant_id=tenant.id, repo_id=repo.id, event_type="issues",
                 payload_json={}, payload_hash="a" * 64, received_at=NOW - timedelta(days=31)),
        RawEvent(tenant_id=tenant.id, repo_id=repo.id, event_type="issues",
                 payload_json={}, payload_hash="b" * 64, received_at=NOW - timedelta(days=1)),
        PulseResponse(tenant_id=tenant.id, week_start=date(2026, 8, 3),
                      respondent_key="old-key", satisfaction=3, learning=3, support=3,
                      created_at=NOW - timedelta(days=100)),
        PulseResponse(tenant_id=tenant.id, week_start=date(2026, 12, 7),
                      respondent_key="fresh-key", satisfaction=4, learning=4, support=4,
                      created_at=NOW - timedelta(days=1)),
        MetricDaily(tenant_id=tenant.id, date=(NOW - timedelta(days=400)).date(),
                    metric_key="cycle_time_p50", value=1.0),
        MetricDaily(tenant_id=tenant.id, date=(NOW - timedelta(days=10)).date(),
                    metric_key="cycle_time_p50", value=2.0),
        Summary(tenant_id=tenant.id, period_start=old.date(), period_end=old.date(),
                model="test", prompt_version="1", facts_hash="c" * 64, content="old"),
        Summary(tenant_id=tenant.id, period_start=NOW.date(), period_end=NOW.date(),
                model="test", prompt_version="1", facts_hash="d" * 64, content="fresh"),
        _finding(tenant.id, repo.id, "old", NOW - timedelta(days=400)),
        _finding(tenant.id, repo.id, "fresh", NOW - timedelta(days=10)),
        _finding(tenant.id, repo.id, "gone", NOW - timedelta(days=400), deleted=NOW - timedelta(days=30)),
        _issue(tenant.id, repo.id, 8101, NOW - timedelta(days=400), "alice-member"),
        _issue(tenant.id, repo.id, 8102, NOW - timedelta(days=2), "alice-member"),
        _issue(tenant.id, repo.id, 8103, NOW - timedelta(days=400), None),
    ])
    session.commit()

    counts = run_retention(session, now=NOW)

    assert counts == {
        "raw_events_deleted": 1,
        "pulse_deleted": 1,
        "metrics_daily_deleted": 1,
        "summaries_deleted": 1,
        "findings_soft_deleted": 1,
        "logins_anonymized": 1,
        "members_purged": 0,
    }
    assert len(session.exec(select(RawEvent)).all()) == 1
    assert len(session.exec(select(PulseResponse)).all()) == 1
    assert len(session.exec(select(MetricDaily)).all()) == 1
    assert len(session.exec(select(Summary)).all()) == 1
    findings = {f.dedupe_key: f for f in session.exec(select(Finding)).all()}
    assert findings["retention-old"].deleted_at == NOW.replace(tzinfo=None)
    assert findings["retention-fresh"].deleted_at is None
    issues = {i.github_id: i for i in session.exec(select(Issue)).all()}
    assert issues[8101].author_login is None
    assert issues[8102].author_login == "alice-member"
    audits = session.exec(select(AuditLog).where(AuditLog.action == "retention.run")).all()
    assert len(audits) == 1

    second = run_retention(session, now=NOW)
    assert all(value == 0 for value in second.values())


def test_audit_rows_are_never_purged(session: Session) -> None:
    tenant, repo, _member = _seed(session, "retention-audit-keep")
    session.add(RawEvent(
        tenant_id=tenant.id, repo_id=repo.id, event_type="issues",
        payload_json={}, payload_hash="e" * 64,
        received_at=NOW - timedelta(days=40),
    ))
    session.commit()

    run_retention(session, now=NOW)
    before = len(session.exec(select(AuditLog)).all())
    assert before >= 1

    run_retention(session, now=NOW + timedelta(days=800))
    after = session.exec(select(AuditLog)).all()
    actions = [a.action for a in after]
    assert "retention.run" in actions
    # Append-only: the second run added nothing to purge, and no audit
    # row was ever deleted (count only grows via the new run's entry).
    assert len(after) >= before


def test_purge_member_personal_data(session: Session) -> None:
    tenant, repo, member = _seed(session, "purge-test")
    other = session.exec(
        select(Member).where(Member.tenant_id == tenant.id, Member.login == "bob-member")
    ).one()
    weeks = [date(2026, 11, 30), date(2026, 12, 7)]
    for week in weeks:
        session.add(PulseResponse(
            tenant_id=tenant.id, week_start=week,
            respondent_key=respondent_key_for(member.id, week),
            satisfaction=5, learning=5, support=5,
        ))
        session.add(PulseResponse(
            tenant_id=tenant.id, week_start=week,
            respondent_key=respondent_key_for(other.id, week),
            satisfaction=1, learning=1, support=1,
        ))
    issue = _issue(tenant.id, repo.id, 8201, NOW - timedelta(days=3), "alice-member")
    session.add(issue)
    session.flush()
    session.add(Consent(
        tenant_id=tenant.id, member_id=member.id, scope_item="ai_signal",
        consent_version=1,
    ))
    session.commit()

    counts = purge_member_personal_data(session, tenant_id=tenant.id, member_id=member.id)

    assert counts == {"pulse_deleted": 2, "logins_anonymized": 1, "consents_withdrawn": 1}
    remaining = session.exec(select(PulseResponse)).all()
    assert len(remaining) == 2
    assert all(row.satisfaction == 1 for row in remaining)
    refreshed = session.get(Member, member.id)
    assert refreshed is not None
    assert refreshed.login.startswith("withdrawn-")
    assert refreshed.active is False
    consent = session.exec(select(Consent)).one()
    assert consent.withdrawn_at is not None
    assert consent.purged_at is None  # ai_signal is not an ingestion purge obligation
    actions = [a.action for a in session.exec(select(AuditLog)).all()]
    assert "member.personal_data_purged" in actions


def test_purge_member_is_scoped_to_tenant_and_scrubs_assignees(session: Session) -> None:
    tenant_a, repo_a, member_a = _seed(session, "purge-tenant-a")
    tenant_b = Tenant(slug="purge-tenant-b", name="purge-tenant-b")
    session.add(tenant_b)
    session.commit()
    member_b = Member(tenant_id=tenant_b.id, github_id=9302, login="alice-member")
    installation_b = Installation(
        tenant_id=tenant_b.id, installation_id=780, account_login="duyendojhs"
    )
    session.add_all([member_b, installation_b])
    session.commit()
    repo_b = Repository(
        tenant_id=tenant_b.id,
        installation_id=installation_b.id,
        github_id=891,
        full_name="duyendojhs/other",
    )
    session.add(repo_b)
    session.commit()
    # Both tenants have metadata attributed to the same GitHub login.
    issue_a = _issue(tenant_a.id, repo_a.id, 8301, NOW - timedelta(days=3), "alice-member")
    issue_a.assignee_logins = ["alice-member", "bob-member"]
    issue_b = _issue(tenant_b.id, repo_b.id, 8302, NOW - timedelta(days=3), "alice-member")
    issue_b.assignee_logins = ["alice-member"]
    session.add_all([issue_a, issue_b])
    session.add(Consent(
        tenant_id=tenant_a.id, member_id=member_a.id, scope_item="ingestion",
        consent_version=1,
    ))
    consent_b = Consent(
        tenant_id=tenant_b.id, member_id=member_b.id, scope_item="ingestion",
        consent_version=1,
    )
    session.add(consent_b)
    session.commit()

    counts = purge_member_personal_data(
        session, tenant_id=tenant_a.id, member_id=member_a.id
    )

    assert counts["logins_anonymized"] == 1
    refreshed_a = session.get(Issue, issue_a.id)
    refreshed_b = session.get(Issue, issue_b.id)
    assert refreshed_a is not None and refreshed_a.author_login is None
    assert refreshed_a.assignee_logins == ["bob-member"]
    assert refreshed_b is not None and refreshed_b.author_login == "alice-member"
    assert refreshed_b.assignee_logins == ["alice-member"]

    other_member = session.get(Member, member_b.id)
    assert other_member is not None
    assert other_member.login == "alice-member"
    assert other_member.active is True
    other_consent = session.get(Consent, consent_b.id)
    assert other_consent is not None and other_consent.withdrawn_at is None
    assert other_consent.purged_at is None
    purged_consent_a = session.exec(
        select(Consent).where(
            Consent.tenant_id == tenant_a.id,
            Consent.member_id == member_a.id,
            Consent.scope_item == "ingestion",
        )
    ).one()
    assert purged_consent_a.withdrawn_at is not None
    assert purged_consent_a.purged_at is not None
    audits_b = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant_b.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert audits_b == []

    # A member id from another tenant cannot be purged through this tenant.
    try:
        purge_member_personal_data(
            session, tenant_id=tenant_a.id, member_id=member_b.id
        )
    except ValueError as exc:
        assert "member not found in tenant" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("cross-tenant purge must be rejected")


def test_run_retention_audit_failure_rolls_back_and_retry_succeeds(
    engine: object, session: Session
) -> None:
    """F08 Exp A: Audit failure rolls back expired cleanup; retry deletes and audits."""
    tenant, repo, member = _seed(session, "f08-audit-rollback")
    old = NOW - timedelta(days=105)
    session.add(
        RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            delivery_id="f08-expired-raw",
            event_type="issues",
            payload_json={"action": "opened"},
            payload_hash="h-f08",
            received_at=old,
        )
    )
    session.add(
        PulseResponse(
            tenant_id=tenant.id,
            week_start=old.date(),
            respondent_key=respondent_key_for(member.id, old.date()),
            satisfaction=3,
            learning=3,
            support=3,
            created_at=old,
        )
    )
    session.commit()

    with (
        patch.object(AuditService, "append", side_effect=RuntimeError("audit unavailable")),
        pytest.raises(RuntimeError, match="audit unavailable"),
    ):
        run_retention(session, now=NOW)

    with Session(engine) as fresh:  # type: ignore[arg-type]
        assert len(fresh.exec(select(RawEvent).where(RawEvent.tenant_id == tenant.id)).all()) == 1
        assert len(fresh.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all()) == 1
        assert len(fresh.exec(select(AuditLog).where(AuditLog.tenant_id == tenant.id)).all()) == 0

    counts = run_retention(session, now=NOW)
    assert counts["raw_events_deleted"] == 1
    assert counts["pulse_deleted"] == 1

    with Session(engine) as fresh:  # type: ignore[arg-type]
        assert len(fresh.exec(select(RawEvent).where(RawEvent.tenant_id == tenant.id)).all()) == 0
        assert len(fresh.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all()) == 0
        audits = fresh.exec(select(AuditLog).where(AuditLog.tenant_id == tenant.id)).all()
        assert [a.action for a in audits] == ["retention.run"]


def test_run_retention_second_purge_failure_rolls_back_entire_sweep(
    engine: object, session: Session
) -> None:
    """F08 Exp B: Failure during second purge rolls back expired rows and first purge."""
    tenant, repo, alice = _seed(session, "f08-partial-purge")
    bob = session.exec(
        select(Member).where(Member.tenant_id == tenant.id, Member.login == "bob-member")
    ).one()
    old = NOW - timedelta(days=105)
    session.add(
        RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            delivery_id="f08-partial-raw",
            event_type="issues",
            payload_json={"action": "opened"},
            payload_hash="h-f08-p",
            received_at=old,
        )
    )
    session.add(
        PulseResponse(
            tenant_id=tenant.id,
            week_start=old.date(),
            respondent_key=respondent_key_for(alice.id, old.date()),
            satisfaction=4,
            learning=4,
            support=4,
            created_at=old,
        )
    )
    for member in (alice, bob):
        grant_consent(session, tenant.id, member.id, "ingestion")
        withdraw_consent(session, tenant.id, member.id, "ingestion")
    session.commit()

    calls = 0

    def _fail_second(*args: object, **kwargs: object) -> tuple[str, dict[str, int]]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("second purge fault")
        return execute_member_purge(*args, **kwargs)  # type: ignore[arg-type]

    with (
        patch.object(retention_mod, "execute_member_purge", side_effect=_fail_second),
        pytest.raises(RuntimeError, match="second purge fault"),
    ):
        run_retention(session, now=NOW)

    with Session(engine) as fresh:  # type: ignore[arg-type]
        assert len(fresh.exec(select(RawEvent).where(RawEvent.tenant_id == tenant.id)).all()) == 1
        assert len(fresh.exec(select(PulseResponse).where(PulseResponse.tenant_id == tenant.id)).all()) == 1
        consents = fresh.exec(select(Consent).where(Consent.tenant_id == tenant.id)).all()
        assert sum(c.purged_at is not None for c in consents) == 0
        assert fresh.exec(select(AuditLog).where(AuditLog.tenant_id == tenant.id)).all() == []


def test_execute_member_purge_eligibility_error_respects_commit_ownership(
    engine: object, session: Session
) -> None:
    """commit=True rolls back on eligibility error; commit=False preserves caller tx."""
    tenant, repo, alice = _seed(session, "f08-elig-owner")
    grant_consent(session, tenant.id, alice.id, "ingestion")
    withdraw_consent(session, tenant.id, alice.id, "ingestion")
    session.commit()

    with (
        patch.object(
            retention_mod,
            "ingestion_purge_eligibility",
            side_effect=InvalidConsentStateError("corrupt state"),
        ),
        pytest.raises(InvalidConsentStateError),
    ):
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
            commit=True,
        )

    # Caller-owned transaction (commit=False) must NOT rollback unrelated pending work.
    sentinel = _issue(tenant.id, repo.id, 99901, NOW, "keep-me")
    session.add(sentinel)
    session.flush()
    with (
        patch.object(
            retention_mod,
            "ingestion_purge_eligibility",
            side_effect=InvalidConsentStateError("corrupt state"),
        ),
        pytest.raises(InvalidConsentStateError),
    ):
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=alice.id,
            require_withdrawn_ingestion=True,
            commit=False,
        )
    session.commit()

    with Session(engine) as fresh:  # type: ignore[arg-type]
        kept = fresh.exec(select(Issue).where(Issue.github_id == 99901)).first()
        assert kept is not None and kept.author_login == "keep-me"


def test_run_retention_anonymizes_issue_fields_under_autoflush_false(
    engine: object,
) -> None:
    """Single-pass Issue anonymization preserves counts even with autoflush=False."""
    with Session(engine, autoflush=False) as s:  # type: ignore[arg-type]
        tenant, repo, _alice = _seed(s, "f05-autoflush-off")
        old = NOW - timedelta(days=400)
        issue = Issue(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=77701,
            number=1,
            title="Old issue",
            state="closed",
            author_login="alice-member",
            closed_by_login="bob-member",
            assignee_logins=["alice-member", "bob-member"],
            created_at=old,
            updated_at=old,
        )
        s.add(issue)
        s.commit()

        counts = run_retention(s, now=NOW)
        assert counts["logins_anonymized"] == 3

    with Session(engine) as fresh:  # type: ignore[arg-type]
        row = fresh.exec(select(Issue).where(Issue.github_id == 77701)).one()
        assert row.author_login is None
        assert row.closed_by_login is None
        assert row.assignee_logins == []


def test_run_retention_empty_sweep_closes_transaction_and_no_warning(
    engine: object,
) -> None:
    """Empty sweep emits no legacy warning and leaves no open transaction."""
    with patch.object(retention_mod.logger, "warning") as warn, Session(engine) as s:  # type: ignore[arg-type]
        counts = run_retention(s, now=NOW)
        assert counts == {
            "raw_events_deleted": 0,
            "pulse_deleted": 0,
            "metrics_daily_deleted": 0,
            "summaries_deleted": 0,
            "findings_soft_deleted": 0,
            "logins_anonymized": 0,
            "members_purged": 0,
        }
        assert s.in_transaction() is False
        assert warn.call_count == 0


def test_run_retention_f09_global_legacy_warning_and_session_state(
    engine: object,
) -> None:
    """F09: Global legacy warning stays visible across tenants with zero PII."""
    old = NOW - timedelta(days=105)
    with Session(engine) as s:  # type: ignore[arg-type]
        ta = Tenant(slug="f09-a", name="F09 A")
        s.add(ta)
        s.flush()
        ma = Member(tenant_id=ta.id, github_id=9101, login="legacy-alice", active=False)
        s.add(ma)
        s.flush()
        grant_consent(s, ta.id, ma.id, "ingestion")
        ca, _ = withdraw_consent(s, ta.id, ma.id, "ingestion")
        ca.legacy_unreconciled = True
        s.add(ca)
        s.commit()
        ta_id, ma_id, ca_id = ta.id, ma.id, ca.id

    # 1. Legacy-only tenant: warns once with count 1 and closes empty transaction.
    with patch.object(retention_mod.logger, "warning") as warn, Session(engine) as s:  # type: ignore[arg-type]
        counts = run_retention(s, now=NOW)
        assert counts["members_purged"] == 0
        assert s.in_transaction() is False
        assert warn.call_count == 1
        assert warn.call_args[0][1] == 1

    # 2. Legacy-only tenant A + expired RawEvent tenant B: warning MUST remain 1.
    with Session(engine) as s:  # type: ignore[arg-type]
        tb = Tenant(slug="f09-b", name="F09 B")
        s.add(tb)
        s.flush()
        inst_b = Installation(tenant_id=tb.id, installation_id=9201, account_login="f09-org-b")
        s.add(inst_b)
        s.flush()
        repo_b = Repository(
            tenant_id=tb.id,
            installation_id=inst_b.id,
            github_id=9301,
            full_name="f09-org-b/repo",
        )
        s.add(repo_b)
        s.flush()
        s.add(
            RawEvent(
                tenant_id=tb.id,
                repo_id=repo_b.id,
                delivery_id="f09-exp-b",
                event_type="issues",
                payload_json={"action": "opened"},
                payload_hash="h-f09-b",
                received_at=old,
            )
        )
        s.commit()
        tb_id = tb.id

    with patch.object(retention_mod.logger, "warning") as warn, Session(engine) as s:  # type: ignore[arg-type]
        counts = run_retention(s, now=NOW)
        assert counts["raw_events_deleted"] == 1
        assert counts["members_purged"] == 0
        assert s.in_transaction() is False
        assert warn.call_count == 1
        msg = warn.call_args[0][0] % warn.call_args[0][1:]
        assert "1 ambiguous legacy withdrawal" in msg
        for secret in (str(ta_id), str(ma_id), str(ca_id), "legacy-alice"):
            assert secret not in msg

    # 3 & 4. Multiple tenants with legacy rows + ordinary pending withdrawal mixed in.
    with Session(engine) as s:  # type: ignore[arg-type]
        tc = Tenant(slug="f09-c", name="F09 C")
        s.add(tc)
        s.flush()
        mc1 = Member(tenant_id=tc.id, github_id=9401, login="legacy-c1", active=False)
        mc2 = Member(tenant_id=tc.id, github_id=9402, login="ordinary-c2", active=True)
        s.add_all([mc1, mc2])
        s.flush()
        grant_consent(s, tc.id, mc1.id, "ingestion")
        c_leg_c, _ = withdraw_consent(s, tc.id, mc1.id, "ingestion")
        c_leg_c.legacy_unreconciled = True
        s.add(c_leg_c)
        grant_consent(s, tc.id, mc2.id, "ingestion")
        withdraw_consent(s, tc.id, mc2.id, "ingestion")
        s.commit()
        c_leg_c_id = c_leg_c.id

    with patch.object(retention_mod.logger, "warning") as warn, Session(engine) as s:  # type: ignore[arg-type]
        counts = run_retention(s, now=NOW)
        assert counts["members_purged"] == 1
        assert s.in_transaction() is False
        assert warn.call_count == 1
        assert warn.call_args[0][1] == 2

    # 6. Repeated sweep keeps accurate warning count and never reconciles/purges legacy.
    with patch.object(retention_mod.logger, "warning") as warn, Session(engine) as s:  # type: ignore[arg-type]
        counts = run_retention(s, now=NOW)
        assert counts["members_purged"] == 0
        assert s.in_transaction() is False
        assert warn.call_count == 1
        assert warn.call_args[0][1] == 2

    with Session(engine) as fresh:  # type: ignore[arg-type]
        assert fresh.exec(select(AuditLog).where(AuditLog.tenant_id == ta_id)).all() == []
        assert [a.action for a in fresh.exec(select(AuditLog).where(AuditLog.tenant_id == tb_id)).all()] == [
            "retention.run"
        ]
        for lid in (ca_id, c_leg_c_id):
            row = fresh.get(Consent, lid)
            assert row is not None and row.legacy_unreconciled is True and row.purged_at is None

    # 5. Once legacy rows are cleared, warning count drops to 0.
    with Session(engine) as s:  # type: ignore[arg-type]
        for lid in (ca_id, c_leg_c_id):
            row = s.get(Consent, lid)
            assert row is not None
            row.legacy_unreconciled = False
            row.purged_at = NOW
            s.add(row)
        s.commit()

    with patch.object(retention_mod.logger, "warning") as warn, Session(engine) as s:  # type: ignore[arg-type]
        run_retention(s, now=NOW)
        assert s.in_transaction() is False
        assert warn.call_count == 0
