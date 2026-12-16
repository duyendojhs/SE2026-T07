"""Retention rules and member purge (#70)."""

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.ingestion.retention import purge_member_personal_data, run_retention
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
    actions = [a.action for a in session.exec(select(AuditLog)).all()]
    assert "member.personal_data_purged" in actions
