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
    AuditLog,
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


def inventory_ingestion_withdrawals(session: Session) -> dict[str, int]:
    """Read-only, zero-PII aggregate diagnostic for ingestion withdrawals.

    Returns counts only (never member IDs, tenant IDs, logins, or resources).
    Used before enabling destructive sweeps on databases with historical rows.
    """
    all_ingestion = session.exec(
        select(Consent).where(Consent.scope_item == INGESTION_CONSENT_SCOPE)
    ).all()
    withdrawn_rows = [row for row in all_ingestion if row.withdrawn_at is not None]
    active_keys = {
        (row.tenant_id, row.member_id, row.consent_version)
        for row in all_ingestion
        if row.withdrawn_at is None
    }
    by_member: dict[tuple[uuid.UUID, uuid.UUID], list[Consent]] = {}
    for row in withdrawn_rows:
        by_member.setdefault((row.tenant_id, row.member_id), []).append(row)

    with_active_regrant = 0
    active_member_no_regrant = 0
    verified_already_anonymized_no_regrant = 0
    ambiguous_inactive_or_unverified = 0
    distinct_members_with_purge_audit = 0

    for (tenant_id, member_id), rows in by_member.items():
        has_audit = (
            session.exec(
                select(AuditLog.id).where(
                    AuditLog.tenant_id == tenant_id,
                    AuditLog.action == "member.personal_data_purged",
                    AuditLog.resource == f"member:{member_id}",
                )
            ).first()
            is not None
        )
        if has_audit:
            distinct_members_with_purge_audit += 1
        if any(
            (tenant_id, member_id, row.consent_version) in active_keys
            for row in rows
        ):
            with_active_regrant += 1
            continue
        if all(row.purged_at is not None for row in rows):
            continue
        member = session.get(Member, member_id)
        if member is None or member.tenant_id != tenant_id:
            ambiguous_inactive_or_unverified += 1
            continue
        if member.active:
            active_member_no_regrant += 1
            continue
        if any(row.purged_at is not None for row in rows):
            # Prior cycle completed with durable marker; pending row is unambiguous.
            continue
        pulse_rows = session.exec(
            select(PulseResponse).where(PulseResponse.tenant_id == tenant_id)
        ).all()
        keys = {
            respondent_key_for(member_id, pr.week_start) for pr in pulse_rows
        }
        has_pulse = any(pr.respondent_key in keys for pr in pulse_rows)
        has_active_consent = (
            session.exec(
                select(Consent.id).where(
                    Consent.tenant_id == tenant_id,
                    Consent.member_id == member_id,
                    Consent.withdrawn_at == None,
                )
            ).first()
            is not None
        )
        if (
            member.login == _withdrawn_login(member_id)
            and member.display_name is None
            and not has_pulse
            and not has_active_consent
        ):
            verified_already_anonymized_no_regrant += 1
        else:
            ambiguous_inactive_or_unverified += 1

    return {
        "total_ingestion_withdrawn": len(withdrawn_rows),
        "pending_unpurged": sum(1 for row in withdrawn_rows if row.purged_at is None),
        "purged_completed": sum(1 for row in withdrawn_rows if row.purged_at is not None),
        "with_active_regrant": with_active_regrant,
        "active_member_no_regrant": active_member_no_regrant,
        "verified_already_anonymized_no_regrant": verified_already_anonymized_no_regrant,
        "ambiguous_inactive_or_unverified": ambiguous_inactive_or_unverified,
        "distinct_members_with_purge_audit": distinct_members_with_purge_audit,
        "non_default_version_rows": sum(
            1 for row in all_ingestion if row.consent_version != CONSENT_VERSION
        ),
    }


def _purge_withdrawn_ingestion_members(session: Session) -> int:
    """24h backstop: purge members with pending withdrawn ingestion rows.

    Driven by ``ix_consents_pending_ingestion_purge`` rather than
    ``Member.active`` so cycle-2 withdrawals by inactive members are handled
    without re-running already-purged generations.
    """
    candidates = session.exec(
        select(Consent.tenant_id, Consent.member_id)
        .where(
            Consent.scope_item == INGESTION_CONSENT_SCOPE,
            Consent.withdrawn_at != None,
            Consent.purged_at == None,
        )
        .distinct()
        .order_by(cast(Any, Consent.tenant_id), cast(Any, Consent.member_id))
    ).all()
    purged = 0
    for tenant_id, member_id in candidates:
        if (
            ingestion_purge_eligibility(
                session, tenant_id, member_id, allow_multiple_pending=True
            )
            != "withdrawn"
        ):
            continue
        status, _counts = execute_member_purge(
            session,
            tenant_id=tenant_id,
            member_id=member_id,
            require_withdrawn_ingestion=True,
            allow_multiple_pending=True,
            skip_ambiguous_legacy=True,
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
    allow_multiple_pending: bool = False,
    skip_ambiguous_legacy: bool = False,
    commit: bool = True,
) -> tuple[str, dict[str, int]]:
    """Run an ADR-013 member purge under a per-member row lock.

    Consent-scoped callers (worker, inline fallback, retention sweep) rely on
    ``consents.purged_at`` rather than member/data-absence heuristics:
    - ``skipped_regranted``: active ingestion grant exists.
    - ``skipped_already_purged``: target/all withdrawn row(s) already purged.
    - ``skipped_ambiguous``: multiple pending rows without a target consent id.
    - ``skipped_ambiguous_legacy``: inactive member with only pre-migration
      ``purged_at IS NULL`` rows (preserved for operator reconciliation).
    - ``skipped_stale``: no matching withdrawn ingestion obligation.
    """
    zero_counts = {
        "pulse_deleted": 0,
        "logins_anonymized": 0,
        "consents_withdrawn": 0,
    }
    member = lock_member(session, tenant_id, member_id)
    if member is None:
        raise ValueError("member not found in tenant")

    consent_scoped = (
        require_withdrawn_ingestion or expected_withdrawn_consent_id is not None
    )
    if consent_scoped:
        eligibility = ingestion_purge_eligibility(
            session,
            tenant_id,
            member_id,
            expected_withdrawn_consent_id=expected_withdrawn_consent_id,
            allow_multiple_pending=allow_multiple_pending,
            version=CONSENT_VERSION,
        )
        if eligibility == "regranted":
            return "skipped_regranted", zero_counts
        if eligibility == "already_purged":
            return "skipped_already_purged", zero_counts
        if eligibility == "ambiguous":
            return "skipped_ambiguous", zero_counts
        if eligibility != "withdrawn":
            return "skipped_stale", zero_counts

    pending_ingestion = list(
        session.exec(
            select(Consent)
            .where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == member_id,
                Consent.scope_item == INGESTION_CONSENT_SCOPE,
                Consent.consent_version == CONSENT_VERSION,
                Consent.withdrawn_at != None,
                Consent.purged_at == None,
            )
            .execution_options(populate_existing=True)
        ).all()
    )
    if skip_ambiguous_legacy and not member.active and pending_ingestion:
        has_completed_generation = (
            session.exec(
                select(Consent.id).where(
                    Consent.tenant_id == tenant_id,
                    Consent.member_id == member_id,
                    Consent.scope_item == INGESTION_CONSENT_SCOPE,
                    Consent.consent_version == CONSENT_VERSION,
                    Consent.purged_at != None,
                )
            ).first()
            is not None
        )
        if not has_completed_generation:
            return "skipped_ambiguous_legacy", zero_counts

    withdrawn_login = _withdrawn_login(member_id)
    tenant_pulse_rows = session.exec(
        select(PulseResponse).where(PulseResponse.tenant_id == tenant_id)
    ).all()
    keys = {
        respondent_key_for(member_id, row.week_start) for row in tenant_pulse_rows
    }
    doomed = [row for row in tenant_pulse_rows if row.respondent_key in keys]
    consents = list(
        session.exec(
            select(Consent)
            .where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == member_id,
                Consent.withdrawn_at == None,
            )
            .execution_options(populate_existing=True)
        ).all()
    )
    if (
        not consent_scoped
        and not member.active
        and member.login == withdrawn_login
        and member.display_name is None
        and not doomed
        and not consents
        and not pending_ingestion
    ):
        return "skipped_already_purged", zero_counts

    try:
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
        stamped_ingestion_ids: list[str] = []
        for consent in consents:
            consent.withdrawn_at = now
            if (
                consent.scope_item == INGESTION_CONSENT_SCOPE
                and consent.consent_version == CONSENT_VERSION
            ):
                consent.purged_at = now
                stamped_ingestion_ids.append(str(consent.id))
            session.add(consent)
        for pending_row in pending_ingestion:
            pending_row.purged_at = now
            stamped_ingestion_ids.append(str(pending_row.id))
            session.add(pending_row)

        member.login = withdrawn_login
        member.display_name = None
        member.active = False
        session.add(member)
        session.flush()

        audit_payload: dict[str, Any] = {
            "pulse_deleted": pulse_deleted,
            "logins_anonymized": anonymized,
            "purged_consent_ids": sorted(set(stamped_ingestion_ids)),
        }
        if expected_withdrawn_consent_id is not None:
            audit_payload["triggered_by_consent_id"] = str(
                expected_withdrawn_consent_id
            )
        AuditService().append(
            session,
            tenant_id=tenant_id,
            actor_id="system:retention",
            action="member.personal_data_purged",
            resource=f"member:{member_id}",
            request_payload=audit_payload,
        )
        if commit:
            session.commit()
        else:
            session.flush()
    except Exception:
        session.rollback()
        raise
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
