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
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import column, func, inspect, or_, table
from sqlalchemy import select as sa_select
from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.audit.service import AuditService
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_INGESTION,
    ingestion_purge_eligibility,
    lock_member,
)
from app.ingestion.privacy import (
    canonical_payload_hash,
    filter_for_single_member,
    is_withdrawn_placeholder_login,
    redact_payload_for_withdrawal,
)
from app.models import (
    AuditLog,
    Comment,
    Commit,
    Consent,
    Finding,
    Issue,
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
logger = logging.getLogger(__name__)


def _withdrawn_login(member_id: uuid.UUID) -> str:
    digest = hashlib.sha256(str(member_id).encode()).hexdigest()[:12]
    return f"withdrawn-{digest}"


def _consents_columns(session: Session) -> set[str]:
    """Return actual column names present on the database ``consents`` table."""
    return {
        col["name"]
        for col in inspect(session.connection()).get_columns("consents")
    }


def inventory_ingestion_withdrawals(session: Session) -> dict[str, int]:
    """Read-only, zero-PII aggregate diagnostic for ingestion withdrawals.

    Uses SQLAlchemy Core inspection so it runs safely across all three schema
    levels: ``a3b4c5d6e7f8`` (neither column), ``c4d5e6f7a8b9`` (``purged_at``
    only), and ``d5e6f7a8b9c0`` (``purged_at`` and ``legacy_unreconciled``).
    Returns integer counts only (zero PII).
    """
    present = _consents_columns(session)
    has_purged_at = "purged_at" in present
    has_legacy = "legacy_unreconciled" in present
    consent_cols: list[Any] = [
        column("id"),
        column("tenant_id"),
        column("member_id"),
        column("scope_item"),
        column("consent_version"),
        column("withdrawn_at"),
    ]
    if has_purged_at:
        consent_cols.append(column("purged_at"))
    if has_legacy:
        consent_cols.append(column("legacy_unreconciled"))
    consents_t = table("consents", *consent_cols)
    raw_consents = session.execute(sa_select(*consent_cols).select_from(consents_t)).all()

    all_ingestion: list[dict[str, Any]] = []
    active_non_ingestion: set[tuple[Any, Any]] = set()
    invalid_purged_without_withdrawn = 0
    invalid_legacy_unreconciled_state = 0
    legacy_unreconciled_rows = 0

    for row in raw_consents:
        mapping = row._mapping
        scope = mapping["scope_item"]
        withdrawn_at = mapping["withdrawn_at"]
        purged_at = mapping["purged_at"] if has_purged_at else None
        legacy_flag = bool(mapping["legacy_unreconciled"]) if has_legacy else False

        if withdrawn_at is None and purged_at is not None:
            invalid_purged_without_withdrawn += 1
        if legacy_flag and not (
            scope == INGESTION_CONSENT_SCOPE
            and withdrawn_at is not None
            and purged_at is None
        ):
            invalid_legacy_unreconciled_state += 1
        if (
            legacy_flag
            and scope == INGESTION_CONSENT_SCOPE
            and withdrawn_at is not None
            and purged_at is None
        ):
            legacy_unreconciled_rows += 1

        if withdrawn_at is None and scope != INGESTION_CONSENT_SCOPE:
            active_non_ingestion.add((mapping["tenant_id"], mapping["member_id"]))
        if scope == INGESTION_CONSENT_SCOPE:
            all_ingestion.append(
                {
                    "id": mapping["id"],
                    "tenant_id": mapping["tenant_id"],
                    "member_id": mapping["member_id"],
                    "consent_version": mapping["consent_version"],
                    "withdrawn_at": withdrawn_at,
                    "purged_at": purged_at,
                    "legacy_unreconciled": legacy_flag,
                }
            )

    withdrawn_rows = [r for r in all_ingestion if r["withdrawn_at"] is not None]
    active_ingestion_keys = {
        (r["tenant_id"], r["member_id"], r["consent_version"])
        for r in all_ingestion
        if r["withdrawn_at"] is None
    }
    by_member: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    for wrow in withdrawn_rows:
        by_member.setdefault((wrow["tenant_id"], wrow["member_id"]), []).append(wrow)

    # Pre-fetch minimal non-PII member flags and purge audit presence via Core.
    members_t = table(
        "members",
        column("id"),
        column("tenant_id"),
        column("active"),
    )
    members_by_key: dict[tuple[Any, Any], dict[str, Any]] = {}
    audits_with_purge: set[tuple[Any, str]] = set()
    if by_member:
        member_rows = session.execute(
            sa_select(
                members_t.c.id,
                members_t.c.tenant_id,
                members_t.c.active,
            ).select_from(members_t)
        ).all()
        for mrow in member_rows:
            mm = mrow._mapping
            members_by_key[(mm["tenant_id"], mm["id"])] = dict(mm)

        audit_t = table(
            "audit_logs",
            column("tenant_id"),
            column("action"),
            column("resource"),
        )
        audit_rows = session.execute(
            sa_select(audit_t.c.tenant_id, audit_t.c.resource)
            .select_from(audit_t)
            .where(audit_t.c.action == "member.personal_data_purged")
        ).all()
        for arow in audit_rows:
            am = arow._mapping
            audits_with_purge.add((am["tenant_id"], str(am["resource"])))

    with_active_regrant = 0
    active_member_no_regrant = 0
    inactive_member_pending_with_prior_completed_gen = 0
    ambiguous_inactive_or_unverified = 0
    inactive_member_has_active_non_ingestion_consent = 0
    multiple_pending_rows_members = 0
    distinct_members_with_purge_audit = 0

    for (tenant_id, member_id), m_rows in by_member.items():
        if (tenant_id, f"member:{member_id}") in audits_with_purge:
            distinct_members_with_purge_audit += 1
        has_active_regrant = any(
            (tenant_id, member_id, r["consent_version"]) in active_ingestion_keys
            for r in m_rows
        )
        if has_active_regrant:
            with_active_regrant += 1
        default_rows = [
            r for r in m_rows if r["consent_version"] == CONSENT_VERSION
        ]
        pending_rows = [r for r in default_rows if r["purged_at"] is None]
        if not pending_rows:
            continue
        ordinary_pending = [
            r for r in pending_rows if not r["legacy_unreconciled"]
        ]
        legacy_pending = [r for r in pending_rows if r["legacy_unreconciled"]]
        if len(ordinary_pending) > 1 or (not has_legacy and len(pending_rows) > 1):
            multiple_pending_rows_members += 1
        member = members_by_key.get((tenant_id, member_id))
        if member is None:
            ambiguous_inactive_or_unverified += 1
            continue
        if has_legacy:
            if legacy_pending:
                ambiguous_inactive_or_unverified += 1
            elif bool(member["active"]):
                if not has_active_regrant:
                    active_member_no_regrant += 1
            elif not has_active_regrant:
                inactive_member_pending_with_prior_completed_gen += 1
            if not bool(member["active"]) and (tenant_id, member_id) in active_non_ingestion:
                inactive_member_has_active_non_ingestion_consent += 1
            continue
        if bool(member["active"]):
            if not has_active_regrant:
                active_member_no_regrant += 1
            continue
        if (tenant_id, member_id) in active_non_ingestion:
            inactive_member_has_active_non_ingestion_consent += 1
        if any(r["purged_at"] is not None for r in default_rows):
            if not has_active_regrant:
                inactive_member_pending_with_prior_completed_gen += 1
        else:
            ambiguous_inactive_or_unverified += 1

    return {
        "schema_has_purged_at": 1 if has_purged_at else 0,
        "schema_has_legacy_unreconciled": 1 if has_legacy else 0,
        "total_ingestion_withdrawn": len(withdrawn_rows),
        "pending_unpurged": sum(1 for r in withdrawn_rows if r["purged_at"] is None),
        "purged_completed": sum(1 for r in withdrawn_rows if r["purged_at"] is not None),
        "legacy_unreconciled_rows": legacy_unreconciled_rows,
        "with_active_regrant": with_active_regrant,
        "active_member_no_regrant": active_member_no_regrant,
        "inactive_member_pending_with_prior_completed_gen": (
            inactive_member_pending_with_prior_completed_gen
        ),
        "ambiguous_inactive_or_unverified": ambiguous_inactive_or_unverified,
        "inactive_member_has_active_non_ingestion_consent": (
            inactive_member_has_active_non_ingestion_consent
        ),
        "multiple_pending_rows_members": multiple_pending_rows_members,
        "distinct_members_with_purge_audit": distinct_members_with_purge_audit,
        "invalid_purged_without_withdrawn": invalid_purged_without_withdrawn,
        "invalid_legacy_unreconciled_state": invalid_legacy_unreconciled_state,
        "non_default_version_rows": sum(
            1 for r in all_ingestion if r["consent_version"] != CONSENT_VERSION
        ),
    }


def check_legacy_withdrawal_rollout(
    session: Session, *, require_migrated: bool = False
) -> dict[str, Any]:
    """Evaluate whether automated purge/worker activation is safe (zero PII).

    At head ``d5e6f7a8b9c0``, blocks ONLY on unresolved legacy withdrawals
    (``legacy_unreconciled_rows > 0``) or invalid consent states — never on
    ordinary runtime ``multiple_pending_rows_members`` (F12).
    """
    counts = inventory_ingestion_withdrawals(session)
    blockers: dict[str, int] = {}
    if require_migrated and counts["schema_has_purged_at"] == 0:
        blockers["missing_purged_at_column"] = 1
    if require_migrated and counts["schema_has_legacy_unreconciled"] == 0:
        blockers["missing_legacy_unreconciled_column"] = 1
    if counts["invalid_purged_without_withdrawn"] > 0:
        blockers["invalid_purged_without_withdrawn"] = counts[
            "invalid_purged_without_withdrawn"
        ]
    if counts["invalid_legacy_unreconciled_state"] > 0:
        blockers["invalid_legacy_unreconciled_state"] = counts[
            "invalid_legacy_unreconciled_state"
        ]
    if counts["schema_has_legacy_unreconciled"] == 1:
        if counts["legacy_unreconciled_rows"] > 0:
            blockers["legacy_unreconciled_rows"] = counts[
                "legacy_unreconciled_rows"
            ]
    else:
        if counts["ambiguous_inactive_or_unverified"] > 0:
            blockers["ambiguous_inactive_or_unverified"] = counts[
                "ambiguous_inactive_or_unverified"
            ]
        if counts["multiple_pending_rows_members"] > 0:
            blockers["multiple_pending_rows_members"] = counts[
                "multiple_pending_rows_members"
            ]
    return {
        "status": "blocked" if blockers else "pass",
        "schema_has_purged_at": bool(counts["schema_has_purged_at"]),
        "schema_has_legacy_unreconciled": bool(
            counts["schema_has_legacy_unreconciled"]
        ),
        "blockers": blockers,
        "counts": counts,
    }


def reconcile_legacy_withdrawal(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    consent_id: uuid.UUID,
    disposition: str,
    evidence_ref: str,
    operator_id: str,
    confirmed_purged_at: datetime | None = None,
) -> dict[str, Any]:
    """Explicitly reconcile one ambiguous pre-migration ingestion withdrawal.

    Dispositions:
    - ``"mark_purged"``: operator confirmed purge already completed using
      external evidence; stamps ``purged_at``, clears ``legacy_unreconciled``,
      and appends an audit record.
    - ``"execute_purge"``: operator confirmed purge must execute now; runs
      ``execute_member_purge`` targeting ``consent_id``.
    - ``"confirm_superseded"``: operator confirmed no purge occurred because an
      active ingestion re-grant superseded this withdrawal; preserves
      ``withdrawn_at``, keeps ``purged_at`` ``NULL``, clears
      ``legacy_unreconciled`` on this row only, and appends an audit record.
    """
    if disposition not in {"mark_purged", "execute_purge", "confirm_superseded"}:
        raise ValueError(f"unsupported reconciliation disposition: {disposition}")
    if not evidence_ref.strip():
        raise ValueError("evidence_ref is required for reconciliation")
    if not operator_id.strip():
        raise ValueError("operator_id is required for reconciliation")

    consent = session.exec(
        select(Consent)
        .where(Consent.id == consent_id, Consent.tenant_id == tenant_id)
        .execution_options(populate_existing=True)
    ).first()
    if consent is None:
        raise ValueError("consent not found in tenant")
    if consent.scope_item != INGESTION_CONSENT_SCOPE:
        raise ValueError("reconciliation applies only to ingestion consents")

    member = lock_member(session, tenant_id, consent.member_id)
    if member is None:
        raise ValueError("member not found in tenant")

    # Reload consent under the member lock so concurrent writers cannot race.
    consent = session.exec(
        select(Consent)
        .where(Consent.id == consent_id, Consent.tenant_id == tenant_id)
        .execution_options(populate_existing=True)
    ).first()
    if consent is None:
        raise ValueError("consent not found in tenant")
    if consent.scope_item != INGESTION_CONSENT_SCOPE:
        raise ValueError("reconciliation applies only to ingestion consents")
    if consent.withdrawn_at is None:
        raise ValueError("cannot reconcile an active ingestion grant")
    if consent.purged_at is not None:
        return {"status": "skipped_already_purged", "consent_id": str(consent.id)}
    if not consent.legacy_unreconciled:
        if disposition == "confirm_superseded":
            # Only confirm_superseded emits consent.purge_reconciled while
            # leaving purged_at NULL; ordinary pending rows have no such audit.
            prior_confirm = session.exec(
                select(AuditLog.id).where(
                    AuditLog.tenant_id == tenant_id,
                    AuditLog.action == "consent.purge_reconciled",
                    AuditLog.resource == f"consent:{consent.id}",
                )
            ).first()
            if prior_confirm is not None:
                return {
                    "status": "skipped_already_confirmed",
                    "consent_id": str(consent.id),
                }
        raise ValueError("cannot reconcile a non-legacy withdrawal")

    clean_evidence = evidence_ref.strip()
    clean_operator = operator_id.strip()

    if disposition == "confirm_superseded":
        # Verify an active ingestion re-grant exists under the member lock.
        active_regrant = session.exec(
            select(Consent)
            .where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == consent.member_id,
                Consent.scope_item == INGESTION_CONSENT_SCOPE,
                Consent.consent_version == consent.consent_version,
                Consent.withdrawn_at == None,
            )
            .execution_options(populate_existing=True)
        ).first()
        if active_regrant is None:
            raise ValueError(
                "confirm_superseded requires an active ingestion re-grant"
            )
        try:
            consent.legacy_unreconciled = False
            session.add(consent)
            session.flush()
            AuditService().append(
                session,
                tenant_id=tenant_id,
                actor_id=clean_operator,
                action="consent.purge_reconciled",
                resource=f"consent:{consent.id}",
                request_payload={
                    "disposition": "confirm_superseded",
                    "consent_id": str(consent.id),
                    "evidence_ref": clean_evidence,
                },
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
        return {
            "status": "confirmed_superseded",
            "consent_id": str(consent.id),
        }

    if disposition == "execute_purge":
        try:
            status, counts = execute_member_purge(
                session,
                tenant_id=tenant_id,
                member_id=consent.member_id,
                expected_withdrawn_consent_id=consent.id,
                require_withdrawn_ingestion=True,
                skip_ambiguous_legacy=False,
                commit=False,
            )
            if status == "purged":
                AuditService().append(
                    session,
                    tenant_id=tenant_id,
                    actor_id=clean_operator,
                    action="consent.purge_reconciled",
                    resource=f"consent:{consent.id}",
                    request_payload={
                        "disposition": "execute_purge",
                        "consent_id": str(consent.id),
                        "evidence_ref": clean_evidence,
                    },
                )
                session.commit()
        except Exception:
            session.rollback()
            raise
        return {"status": status, "consent_id": str(consent.id), **counts}

    # F11: Evidence-backed mark_purged records historical completion on this
    # withdrawn row without disturbing any active re-grant, Pulse, scope b/c,
    # or membership state.
    try:
        stamped_at = confirmed_purged_at or utcnow()
        consent.purged_at = stamped_at
        consent.legacy_unreconciled = False
        session.add(consent)
        session.flush()
        AuditService().append(
            session,
            tenant_id=tenant_id,
            actor_id=clean_operator,
            action="consent.purge_reconciled",
            resource=f"consent:{consent.id}",
            request_payload={
                "disposition": "mark_purged",
                "consent_id": str(consent.id),
                "evidence_ref": clean_evidence,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {
        "status": "marked_purged",
        "consent_id": str(consent.id),
        "purged_at": stamped_at.isoformat(),
    }


def _purge_withdrawn_ingestion_members(session: Session) -> int:
    """24h backstop: purge members with ordinary pending withdrawn ingestion rows.

    Uses ``ix_consents_pending_ingestion_purge`` (excluding unresolved
    ``legacy_unreconciled`` rows) rather than ``Member.active`` so cycle-2
    withdrawals by inactive members execute without touching unresolved legacy
    history or re-running already-purged generations.
    """
    unresolved_legacy = session.exec(
        select(Consent.id).where(
            Consent.scope_item == INGESTION_CONSENT_SCOPE,
            Consent.withdrawn_at != None,
            Consent.purged_at == None,
            Consent.legacy_unreconciled == True,
        )
    ).all()
    if unresolved_legacy:
        logger.warning(
            "retention sweep skipped %d ambiguous legacy withdrawal(s)",
            len(unresolved_legacy),
        )
    candidates = session.exec(
        select(Consent.tenant_id, Consent.member_id)
        .where(
            Consent.scope_item == INGESTION_CONSENT_SCOPE,
            Consent.withdrawn_at != None,
            Consent.purged_at == None,
            Consent.legacy_unreconciled == False,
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

    # Run consent withdrawal purges BEFORE 1-year activity anonymization so
    # lock ordering stays Member -> activity rows across all callers.
    purged_members = _purge_withdrawn_ingestion_members(session)

    meta_cutoff = current - timedelta(days=METADATA_ANONYMIZE_DAYS)
    anonymized = 0
    anonymized += _anonymize_logins(session, Issue, "author_login", "created_at", meta_cutoff)
    anonymized += _anonymize_logins(session, Issue, "closed_by_login", "created_at", meta_cutoff)
    old_issues = session.exec(
        select(Issue).where(cast(Any, Issue.created_at) < meta_cutoff)
    ).all()
    for old_issue in old_issues:
        if old_issue.assignee_logins:
            old_issue.assignee_logins = []
            session.add(old_issue)
            anonymized += 1
    anonymized += _anonymize_logins(session, PullRequest, "author_login", "created_at", meta_cutoff)
    anonymized += _anonymize_logins(session, Review, "reviewer_login", "submitted_at", meta_cutoff)
    anonymized += _anonymize_logins(session, Comment, "author_login", "created_at", meta_cutoff)
    anonymized += _anonymize_logins(session, Commit, "author_login", "committed_at", meta_cutoff)
    session.flush()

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
    skip_ambiguous_legacy: bool = True,
    commit: bool = True,
) -> tuple[str, dict[str, int]]:
    """Run an ADR-013 member purge under a per-member row lock.

    Consent-scoped callers (worker, inline fallback, retention sweep) share
    ``ingestion_purge_eligibility`` and default to
    ``skip_ambiguous_legacy=True`` so un-reconciled pre-migration rows are
    never replayed destructively:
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
            member_active=member.active,
            skip_ambiguous_legacy=skip_ambiguous_legacy,
            version=CONSENT_VERSION,
        )
        if eligibility == "regranted":
            return "skipped_regranted", zero_counts
        if eligibility == "already_purged":
            return "skipped_already_purged", zero_counts
        if eligibility == "ambiguous_legacy":
            return "skipped_ambiguous_legacy", zero_counts
        if eligibility == "ambiguous":
            return "skipped_ambiguous", zero_counts
        if eligibility != "withdrawn":
            return "skipped_stale", zero_counts

    pending_conditions: list[Any] = [
        Consent.tenant_id == tenant_id,
        Consent.member_id == member_id,
        Consent.scope_item == INGESTION_CONSENT_SCOPE,
        Consent.consent_version == CONSENT_VERSION,
        Consent.withdrawn_at != None,
        Consent.purged_at == None,
    ]
    if not skip_ambiguous_legacy and expected_withdrawn_consent_id is not None:
        # Explicit operator execute_purge may stamp ONLY the targeted legacy row
        # alongside ordinary pending rows; untargeted legacy siblings stay untouched.
        pending_conditions.append(
            or_(
                cast(Any, Consent.legacy_unreconciled) == False,
                cast(Any, Consent.id) == expected_withdrawn_consent_id,
            )
        )
    else:
        pending_conditions.append(Consent.legacy_unreconciled == False)
    pending_ingestion = list(
        session.exec(
            select(Consent)
            .where(*pending_conditions)
            .execution_options(populate_existing=True)
        ).all()
    )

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
        display_name = member.display_name
        has_real_login = bool(login and not is_withdrawn_placeholder_login(login))
        login_lower = login.lower() if has_real_login else None
        display_name_lower = (
            display_name.lower()
            if display_name and not is_withdrawn_placeholder_login(display_name)
            else None
        )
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
            targets: set[str] = set()
            if login_lower is not None:
                targets.add(login_lower)
            if model is Commit and display_name_lower is not None:
                targets.add(display_name_lower)
            if not targets and not (clears_assignees and login_lower is not None):
                continue

            tenant_column = cast(Any, model.tenant_id)
            touched: dict[uuid.UUID, Any] = {}
            if targets:
                column = getattr(model, login_attr)
                matched = session.exec(
                    select(model).where(
                        tenant_column == tenant_id,
                        func.lower(column).in_(sorted(targets)),
                    )
                ).all()
                for item in matched:
                    touched[cast(Any, item).id] = item
            if clears_assignees and login_lower is not None:
                candidates = session.exec(
                    select(model).where(tenant_column == tenant_id)
                ).all()
                for item in candidates:
                    assignees = list(cast(Any, item).assignee_logins or [])
                    filtered = [
                        entry
                        for entry in assignees
                        if not (
                            isinstance(entry, str) and entry.lower() == login_lower
                        )
                    ]
                    item_changed = len(filtered) != len(assignees)
                    if item_changed:
                        cast(Any, item).assignee_logins = filtered
                    closed_by = getattr(item, "closed_by_login", None)
                    if isinstance(closed_by, str) and closed_by.lower() == login_lower:
                        item.closed_by_login = None
                        item_changed = True
                    if item_changed:
                        touched[cast(Any, item).id] = item
            for item in touched.values():
                raw_val = getattr(item, login_attr)
                if isinstance(raw_val, str) and raw_val.lower() in targets:
                    setattr(item, login_attr, None)
                session.add(item)
            anonymized += len(touched)
        session.flush()

        raw_filter = filter_for_single_member(
            github_id=member.github_id,
            login=login,
            display_name=display_name,
        )
        raw_events = session.exec(
            select(RawEvent).where(RawEvent.tenant_id == tenant_id)
        ).all()
        for raw_event in raw_events:
            if not raw_event.payload_json:
                continue
            redacted, raw_changed = redact_payload_for_withdrawal(
                raw_event.payload_json, raw_filter
            )
            if raw_changed:
                raw_event.payload_json = redacted
                raw_event.payload_hash = canonical_payload_hash(redacted)
                session.add(raw_event)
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
            pending_row.legacy_unreconciled = False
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
