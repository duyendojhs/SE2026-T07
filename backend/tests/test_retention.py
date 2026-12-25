"""Retention rules and member purge (#70)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.audit.service import PENDING_ANCHORS_KEY
from app.ingestion import retention as retention_module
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


def _finding(
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    key: str,
    detected: datetime,
    deleted: datetime | None = None,
) -> Finding:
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


def _issue(
    tenant_id: uuid.UUID, repo_id: uuid.UUID, github_id: int, created: datetime, author: str | None
) -> Issue:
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
    session.add_all(
        [
            RawEvent(
                tenant_id=tenant.id,
                repo_id=repo.id,
                event_type="issues",
                payload_json={},
                payload_hash="a" * 64,
                received_at=NOW - timedelta(days=31),
            ),
            RawEvent(
                tenant_id=tenant.id,
                repo_id=repo.id,
                event_type="issues",
                payload_json={},
                payload_hash="b" * 64,
                received_at=NOW - timedelta(days=1),
            ),
            PulseResponse(
                tenant_id=tenant.id,
                week_start=date(2026, 8, 3),
                respondent_key="old-key",
                satisfaction=3,
                learning=3,
                support=3,
                created_at=NOW - timedelta(days=100),
            ),
            PulseResponse(
                tenant_id=tenant.id,
                week_start=date(2026, 12, 7),
                respondent_key="fresh-key",
                satisfaction=4,
                learning=4,
                support=4,
                created_at=NOW - timedelta(days=1),
            ),
            MetricDaily(
                tenant_id=tenant.id,
                date=(NOW - timedelta(days=400)).date(),
                metric_key="cycle_time_p50",
                value=1.0,
            ),
            MetricDaily(
                tenant_id=tenant.id,
                date=(NOW - timedelta(days=10)).date(),
                metric_key="cycle_time_p50",
                value=2.0,
            ),
            Summary(
                tenant_id=tenant.id,
                period_start=old.date(),
                period_end=old.date(),
                model="test",
                prompt_version="1",
                facts_hash="c" * 64,
                content="old",
            ),
            Summary(
                tenant_id=tenant.id,
                period_start=NOW.date(),
                period_end=NOW.date(),
                model="test",
                prompt_version="1",
                facts_hash="d" * 64,
                content="fresh",
            ),
            _finding(tenant.id, repo.id, "old", NOW - timedelta(days=400)),
            _finding(tenant.id, repo.id, "fresh", NOW - timedelta(days=10)),
            _finding(
                tenant.id,
                repo.id,
                "gone",
                NOW - timedelta(days=400),
                deleted=NOW - timedelta(days=30),
            ),
            _issue(tenant.id, repo.id, 8101, NOW - timedelta(days=400), "alice-member"),
            _issue(tenant.id, repo.id, 8102, NOW - timedelta(days=2), "alice-member"),
            _issue(tenant.id, repo.id, 8103, NOW - timedelta(days=400), None),
        ]
    )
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
    session.add(
        RawEvent(
            tenant_id=tenant.id,
            repo_id=repo.id,
            event_type="issues",
            payload_json={},
            payload_hash="e" * 64,
            received_at=NOW - timedelta(days=40),
        )
    )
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
        session.add(
            PulseResponse(
                tenant_id=tenant.id,
                week_start=week,
                respondent_key=respondent_key_for(member.id, week),
                satisfaction=5,
                learning=5,
                support=5,
            )
        )
        session.add(
            PulseResponse(
                tenant_id=tenant.id,
                week_start=week,
                respondent_key=respondent_key_for(other.id, week),
                satisfaction=1,
                learning=1,
                support=1,
            )
        )
    issue = _issue(tenant.id, repo.id, 8201, NOW - timedelta(days=3), "alice-member")
    session.add(issue)
    session.flush()
    session.add(
        Consent(
            tenant_id=tenant.id,
            member_id=member.id,
            scope_item="ai_signal",
            consent_version=1,
        )
    )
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
    session.add(
        Consent(
            tenant_id=tenant_a.id,
            member_id=member_a.id,
            scope_item="ingestion",
            consent_version=1,
        )
    )
    consent_b = Consent(
        tenant_id=tenant_b.id,
        member_id=member_b.id,
        scope_item="ingestion",
        consent_version=1,
    )
    session.add(consent_b)
    session.commit()

    counts = purge_member_personal_data(session, tenant_id=tenant_a.id, member_id=member_a.id)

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
        purge_member_personal_data(session, tenant_id=tenant_a.id, member_id=member_b.id)
    except ValueError as exc:
        assert "member not found in tenant" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("cross-tenant purge must be rejected")


@pytest.mark.parametrize("explicit_commit", [None, True])
def test_execute_member_purge_rejects_deferred_audits_with_commit(
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    explicit_commit: bool | None,
) -> None:
    tenant, repo, member = _seed(session, f"purge-defer-guard-{explicit_commit}")
    issue = _issue(tenant.id, repo.id, 8401, NOW - timedelta(days=2), "alice-member")
    session.add(issue)
    consent = Consent(
        tenant_id=tenant.id,
        member_id=member.id,
        scope_item="ingestion",
        consent_version=1,
        granted_at=NOW - timedelta(days=2),
        withdrawn_at=NOW - timedelta(hours=1),
    )
    session.add(consent)
    session.commit()

    sentinel_anchor = (tenant.id, {"checkpoint_id": "keep-me"})
    session.info[PENDING_ANCHORS_KEY] = [sentinel_anchor]
    pending_row = _issue(tenant.id, repo.id, 8402, NOW - timedelta(days=1), "bob-member")
    session.add(pending_row)
    session.flush()

    def fail_called(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("guard must reject before locking or transaction control")

    orig_rollback = session.rollback
    monkeypatch.setattr(retention_module, "lock_tenants", fail_called)
    monkeypatch.setattr(retention_module, "lock_member", fail_called)
    monkeypatch.setattr(session, "commit", fail_called)
    monkeypatch.setattr(session, "rollback", fail_called)

    deferred: list[tuple[uuid.UUID, str, dict[str, Any]]] = []
    kwargs: dict[str, Any] = {
        "tenant_id": tenant.id,
        "member_id": member.id,
        "require_withdrawn_ingestion": True,
        "deferred_audits": deferred,
    }
    if explicit_commit is not None:
        kwargs["commit"] = explicit_commit

    with pytest.raises(ValueError, match="deferred_audits requires commit=False"):
        execute_member_purge(session, **kwargs)

    # Also rejects before missing-member or eligibility lookups.
    with pytest.raises(ValueError, match="deferred_audits requires commit=False"):
        execute_member_purge(
            session,
            tenant_id=tenant.id,
            member_id=uuid.uuid4(),
            deferred_audits=deferred,
            commit=True,
        )

    assert deferred == []
    assert session.info[PENDING_ANCHORS_KEY] == [sentinel_anchor]
    assert session.get(Issue, pending_row.id) is not None
    session.info.pop(PENDING_ANCHORS_KEY, None)
    monkeypatch.setattr(session, "rollback", orig_rollback)
    session.rollback()

    fresh_member = session.get(Member, member.id)
    fresh_consent = session.get(Consent, consent.id)
    fresh_issue = session.get(Issue, issue.id)
    assert fresh_member is not None and fresh_member.active is True
    assert fresh_member.login == "alice-member"
    assert fresh_consent is not None and fresh_consent.purged_at is None
    assert fresh_issue is not None and fresh_issue.author_login == "alice-member"
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id,
                AuditLog.action == "member.personal_data_purged",
            )
        ).all()
        == []
    )


def test_execute_member_purge_deferred_audits_with_commit_false_and_normal_retry(
    session: Session,
) -> None:
    tenant, repo, member = _seed(session, "purge-defer-ok")
    consent = Consent(
        tenant_id=tenant.id,
        member_id=member.id,
        scope_item="ingestion",
        consent_version=1,
        granted_at=NOW - timedelta(days=2),
        withdrawn_at=NOW - timedelta(hours=1),
    )
    session.add(consent)
    session.add(_issue(tenant.id, repo.id, 8410, NOW - timedelta(days=2), "alice-member"))
    session.commit()

    # commit=False defers the audit payload and leaves rollback to the caller.
    deferred: list[tuple[uuid.UUID, str, dict[str, Any]]] = []
    status, _counts = execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=member.id,
        require_withdrawn_ingestion=True,
        commit=False,
        deferred_audits=deferred,
    )
    assert status == "purged"
    assert len(deferred) == 1
    assert deferred[0][0] == tenant.id
    assert deferred[0][1] == f"member:{member.id}"
    assert (
        session.exec(
            select(AuditLog).where(
                AuditLog.tenant_id == tenant.id,
                AuditLog.action == "member.personal_data_purged",
            )
        ).all()
        == []
    )
    session.rollback()

    still = session.get(Member, member.id)
    still_consent = session.get(Consent, consent.id)
    assert still is not None and still.active is True
    assert still_consent is not None and still_consent.purged_at is None

    # Normal commit=True purge writes exactly one audit entry; retry writes none.
    status_ok, _counts = execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=member.id,
        require_withdrawn_ingestion=True,
    )
    assert status_ok == "purged"
    retry_status, _counts = execute_member_purge(
        session,
        tenant_id=tenant.id,
        member_id=member.id,
        require_withdrawn_ingestion=True,
    )
    assert retry_status == "skipped_already_purged"
    audits = session.exec(
        select(AuditLog).where(
            AuditLog.tenant_id == tenant.id,
            AuditLog.action == "member.personal_data_purged",
        )
    ).all()
    assert len(audits) == 1
    assert audits[0].resource == f"member:{member.id}"


def test_run_retention_anonymizes_issue_closed_by_and_assignees(session: Session) -> None:
    tenant, repo, _member = _seed(session, "retention-issue-extra-logins")
    old = NOW - timedelta(days=400)
    fresh = NOW - timedelta(days=5)
    session.add_all(
        [
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=8501,
                number=1,
                title="Old issue with null author but closer and assignees",
                state="closed",
                author_login=None,
                closed_by_login="bob-member",
                assignee_logins=["alice-member", "bob-member"],
                created_at=old,
                updated_at=old,
                closed_at=old,
            ),
            Issue(
                tenant_id=tenant.id,
                repo_id=repo.id,
                github_id=8502,
                number=2,
                title="Fresh issue kept intact",
                state="closed",
                author_login="alice-member",
                closed_by_login="bob-member",
                assignee_logins=["alice-member"],
                created_at=fresh,
                updated_at=fresh,
                closed_at=fresh,
            ),
        ]
    )
    session.commit()

    counts = run_retention(session, now=NOW)
    assert counts["logins_anonymized"] == 2

    issues = {i.github_id: i for i in session.exec(select(Issue)).all()}
    assert issues[8501].closed_by_login is None
    assert issues[8501].assignee_logins == []
    assert issues[8502].closed_by_login == "bob-member"
    assert issues[8502].assignee_logins == ["alice-member"]

    second = run_retention(session, now=NOW)
    assert second["logins_anonymized"] == 0
