"""Retention enforcement (issue #70, ADR-008/ADR-013).

Rules (brief section 5.3):
- raw events: delete after 30 days
- pulse responses: delete after 90 days
- metrics/summaries: delete after 1 year
- findings: soft-delete after 1 year (row kept, `deleted_at` stamped)
- activity metadata logins older than 1 year: anonymized (rows kept so
  aggregates survive)
- audit_logs: NEVER purged (append-only hash chain, D-19)

`purge_member_personal_data` implements the 24h withdrawal duty from
ADR-013 as a service function; there is no HTTP endpoint for it yet.
Note: a later backfill re-ingests author logins from GitHub payloads, so
full withdrawal enforcement at ingestion time is separate follow-up work.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta
from typing import Any, cast

from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.audit.service import AuditService
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_INGESTION,
    ingestion_purge_eligibility,
    lock_member,
)
from app.models import (
    Comment,
    Commit,
    Consent,
    Finding,
    Issue,
    Member,
    MetricDaily,
    PullRequest,
    PulseResponse,
    RawEvent,
    Review,
    Summary,
    utcnow,
)

RAW_RETENTION_DAYS = 30
PULSE_RETENTION_DAYS = 90
AGGREGATE_RETENTION_DAYS = 365
METADATA_ANONYMIZE_DAYS = 365
INGESTION_CONSENT_SCOPE = SCOPE_INGESTION


def _withdrawn_login(member_id: uuid.UUID) -> str:
    digest = hashlib.sha256(str(member_id).encode()).hexdigest()[:12]
    return f"withdrawn-{digest}"


def _purge_withdrawn_ingestion_members(session: Session) -> int:
    """24h backstop: purge members whose ingestion consent was withdrawn
    and not re-granted, and who are not yet anonymized."""
    members = session.exec(
        select(Member)
        .where(Member.active == True)
        .order_by(cast(Any, Member.tenant_id), cast(Any, Member.id))
    ).all()
    purged = 0
    for member in members:
        if (
            ingestion_purge_eligibility(session, member.tenant_id, member.id)
            != "withdrawn"
        ):
            continue
        status, _counts = execute_member_purge(
            session,
            tenant_id=member.tenant_id,
            member_id=member.id,
            require_withdrawn_ingestion=True,
            commit=False,
        )
        if status == "purged":
            purged += 1
    return purged


def _anonymize_logins(
    session: Session, model: type[Any], login_attr: str, time_attr: str, cutoff: datetime
) -> int:
    login_column = getattr(model, login_attr)
    time_column = getattr(model, time_attr)
    rows = session.exec(
        select(model).where(login_column.is_not(None), time_column < cutoff)
    ).all()
    for row in rows:
        setattr(row, login_attr, None)
        session.add(row)
    return len(rows)


def run_retention(session: Session, *, now: datetime | None = None) -> dict[str, int]:
    """Apply all retention rules once. Commits and audits per affected tenant."""
    current = now or utcnow()
    affected_tenants: set[uuid.UUID] = set()

    def _track(rows: Any) -> None:
        for row in rows:
            affected_tenants.add(row.tenant_id)

    raw_cutoff = current - timedelta(days=RAW_RETENTION_DAYS)
    raw_rows = session.exec(
        select(RawEvent).where(cast(Any, RawEvent.received_at) < raw_cutoff)
    ).all()
    _track(raw_rows)
    for raw_row in raw_rows:
        session.delete(raw_row)
    session.flush()

    pulse_cutoff = current - timedelta(days=PULSE_RETENTION_DAYS)
    pulse_rows = session.exec(
        select(PulseResponse).where(cast(Any, PulseResponse.created_at) < pulse_cutoff)
    ).all()
    _track(pulse_rows)
    for pulse_row in pulse_rows:
        session.delete(pulse_row)
    session.flush()

    agg_cutoff = (current - timedelta(days=AGGREGATE_RETENTION_DAYS)).date()
    metric_rows = session.exec(
        select(MetricDaily).where(MetricDaily.date < agg_cutoff)
    ).all()
    _track(metric_rows)
    for metric_row in metric_rows:
        session.delete(metric_row)
    summary_rows = session.exec(
        select(Summary).where(Summary.period_end < agg_cutoff)
    ).all()
    _track(summary_rows)
    for summary_row in summary_rows:
        session.delete(summary_row)
    session.flush()

    finding_cutoff = current - timedelta(days=AGGREGATE_RETENTION_DAYS)
    findings = session.exec(
        select(Finding).where(
            Finding.deleted_at == None,
            cast(Any, Finding.detected_at) < finding_cutoff,
        )
    ).all()
    _track(findings)
    for finding in findings:
        finding.deleted_at = current
        session.add(finding)
    session.flush()

    meta_cutoff = current - timedelta(days=METADATA_ANONYMIZE_DAYS)
    anonymized = 0
    anonymized += _anonymize_logins(session, Issue, "author_login", "created_at", meta_cutoff)
    anonymized += _anonymize_logins(session, PullRequest, "author_login", "created_at", meta_cutoff)
    anonymized += _anonymize_logins(session, Review, "reviewer_login", "submitted_at", meta_cutoff)
    anonymized += _anonymize_logins(session, Comment, "author_login", "created_at", meta_cutoff)
    anonymized += _anonymize_logins(session, Commit, "author_login", "committed_at", meta_cutoff)
    session.flush()

    purged_members = _purge_withdrawn_ingestion_members(session)

    counts = {
        "raw_events_deleted": len(raw_rows),
        "pulse_deleted": len(pulse_rows),
        "metrics_daily_deleted": len(metric_rows),
        "summaries_deleted": len(summary_rows),
        "findings_soft_deleted": len(findings),
        "logins_anonymized": anonymized,
        "members_purged": purged_members,
    }
    audit = AuditService()
    if affected_tenants:
        for tenant_id in sorted(affected_tenants, key=str):
            audit.append(
                session,
                tenant_id=tenant_id,
                actor_id="system:retention",
                action="retention.run",
                resource="retention",
                request_payload={"run_at": current.isoformat()},
            )
    session.commit()
    return counts


def execute_member_purge(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    expected_withdrawn_consent_id: uuid.UUID | None = None,
    require_withdrawn_ingestion: bool = False,
    commit: bool = True,
) -> tuple[str, dict[str, int]]:
    """Run an ADR-013 member purge under a per-member row lock.

    When ``require_withdrawn_ingestion`` or ``expected_withdrawn_consent_id``
    is supplied, skips cleanly if the member holds an active ingestion grant
    (``skipped_regranted``) or lacks the withdrawal obligation
    (``skipped_stale``). Already-anonymized members return
    ``skipped_already_purged`` without emitting duplicate audit entries.
    """
    zero_counts = {
        "pulse_deleted": 0,
        "logins_anonymized": 0,
        "consents_withdrawn": 0,
    }
    member = lock_member(session, tenant_id, member_id)
    if member is None:
        raise ValueError("member not found in tenant")

    if require_withdrawn_ingestion or expected_withdrawn_consent_id is not None:
        eligibility = ingestion_purge_eligibility(
            session,
            tenant_id,
            member_id,
            expected_withdrawn_consent_id=expected_withdrawn_consent_id,
            version=CONSENT_VERSION,
        )
        if eligibility == "regranted":
            return "skipped_regranted", zero_counts
        if eligibility != "withdrawn":
            return "skipped_stale", zero_counts

    withdrawn_login = _withdrawn_login(member_id)
    tenant_pulse_rows = session.exec(
        select(PulseResponse).where(PulseResponse.tenant_id == tenant_id)
    ).all()
    keys = {
        respondent_key_for(member_id, row.week_start) for row in tenant_pulse_rows
    }
    doomed = [row for row in tenant_pulse_rows if row.respondent_key in keys]
    consents = session.exec(
        select(Consent).where(
            Consent.tenant_id == tenant_id,
            Consent.member_id == member_id,
            Consent.withdrawn_at == None,
        )
    ).all()
    if (
        not member.active
        and member.login == withdrawn_login
        and member.display_name is None
        and not doomed
        and not consents
    ):
        return "skipped_already_purged", zero_counts

    login = member.login
    pulse_deleted = 0
    if doomed:
        for row in doomed:
            session.delete(row)
        pulse_deleted = len(doomed)
        session.flush()

    anonymized = 0
    for model, login_attr, clears_assignees in (
        (Issue, "author_login", True),
        (PullRequest, "author_login", False),
        (Review, "reviewer_login", False),
        (Comment, "author_login", False),
        (Commit, "author_login", False),
    ):
        column = getattr(model, login_attr)
        tenant_column = cast(Any, model.tenant_id)
        matched = session.exec(
            select(model).where(tenant_column == tenant_id, column == login)
        ).all()
        touched: dict[uuid.UUID, Any] = {
            cast(Any, item).id: item for item in matched
        }
        if clears_assignees:
            candidates = session.exec(
                select(model).where(tenant_column == tenant_id)
            ).all()
            for item in candidates:
                assignees = list(cast(Any, item).assignee_logins or [])
                if login in assignees:
                    cast(Any, item).assignee_logins = [
                        entry for entry in assignees if entry != login
                    ]
                    touched[cast(Any, item).id] = item
        for item in touched.values():
            if getattr(item, login_attr) == login:
                setattr(item, login_attr, None)
            session.add(item)
        anonymized += len(touched)
    session.flush()

    now = utcnow()
    for consent in consents:
        consent.withdrawn_at = now
        session.add(consent)

    member.login = withdrawn_login
    member.display_name = None
    member.active = False
    session.add(member)
    session.flush()

    AuditService().append(
        session,
        tenant_id=tenant_id,
        actor_id="system:retention",
        action="member.personal_data_purged",
        resource=f"member:{member_id}",
        request_payload={
            "pulse_deleted": pulse_deleted,
            "logins_anonymized": anonymized,
        },
    )
    if commit:
        session.commit()
    else:
        session.flush()
    return "purged", {
        "pulse_deleted": pulse_deleted,
        "logins_anonymized": anonymized,
        "consents_withdrawn": len(consents),
    }


def purge_member_personal_data(
    session: Session, *, tenant_id: uuid.UUID, member_id: uuid.UUID
) -> dict[str, int]:
    """ADR-013 withdrawal purge for one member. Commits on success.

    Deletes the member's pulse rows (by recomputed respondent keys),
    anonymizes their logins across activity metadata, stamps all their
    consents withdrawn, and anonymizes the member row itself.
    """
    _status, counts = execute_member_purge(
        session,
        tenant_id=tenant_id,
        member_id=member_id,
        require_withdrawn_ingestion=False,
        commit=True,
    )
    return counts
