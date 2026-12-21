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
INGESTION_CONSENT_SCOPE = "ingestion"
CONSENT_VERSION = 1


def _purge_withdrawn_ingestion_members(session: Session) -> int:
    """24h backstop: purge members whose ingestion consent was withdrawn
    and not re-granted, and who are not yet anonymized."""
    members = session.exec(select(Member).where(Member.active == True)).all()
    purged = 0
    for member in members:
        tenant_id = member.tenant_id
        member_id = member.id
        history = session.exec(
            select(Consent).where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == member_id,
                Consent.scope_item == INGESTION_CONSENT_SCOPE,
                Consent.consent_version == CONSENT_VERSION,
            )
        ).all()
        if not history:
            continue
        if any(row.withdrawn_at is None for row in history):
            continue
        if not any(row.withdrawn_at is not None for row in history):
            continue
        purge_member_personal_data(session, tenant_id=tenant_id, member_id=member_id)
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


def purge_member_pulse_responses(
    session: Session, *, tenant_id: uuid.UUID, member_id: uuid.UUID
) -> int:
    """Delete one member's pulse rows by recomputing respondent keys.

    Used by both pulse-consent withdrawal (inline) and ingestion withdrawal.
    Does not commit; caller commits.
    """
    tenant_pulse_rows = session.exec(
        select(PulseResponse).where(PulseResponse.tenant_id == tenant_id)
    ).all()
    keys = {
        respondent_key_for(member_id, row.week_start) for row in tenant_pulse_rows
    }
    if not keys:
        return 0
    doomed = [row for row in tenant_pulse_rows if row.respondent_key in keys]
    for row in doomed:
        session.delete(row)
    session.flush()
    return len(doomed)


def purge_member_personal_data(
    session: Session, *, tenant_id: uuid.UUID, member_id: uuid.UUID
) -> dict[str, int]:
    """ADR-013 withdrawal purge for one member. Commits on success.

    Deletes the member's pulse rows (by recomputed respondent keys),
    anonymizes their logins across activity metadata, stamps all their
    consents withdrawn, and anonymizes the member row itself.
    """
    member = session.get(Member, member_id)
    if member is None or member.tenant_id != tenant_id:
        raise ValueError("member not found in tenant")
    login = member.login

    pulse_deleted = purge_member_pulse_responses(
        session, tenant_id=tenant_id, member_id=member_id
    )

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

    consents = session.exec(
        select(Consent).where(
            Consent.member_id == member_id,
            Consent.withdrawn_at == None,
        )
    ).all()
    now = utcnow()
    for consent in consents:
        consent.withdrawn_at = now
        session.add(consent)

    digest = hashlib.sha256(str(member_id).encode()).hexdigest()[:12]
    member.login = f"withdrawn-{digest}"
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
    session.commit()
    return {
        "pulse_deleted": pulse_deleted,
        "logins_anonymized": anonymized,
        "consents_withdrawn": len(consents),
    }
