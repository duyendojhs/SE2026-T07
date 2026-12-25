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
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import and_, column, func, inspect, or_, table
from sqlalchemy import select as sa_select
from sqlmodel import Session, select

from app.api.pulse import respondent_key_for
from app.audit.service import AuditService
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_INGESTION,
    ingestion_purge_eligibility,
    lock_member,
    lock_members_in_order,
    lock_tenants,
)
from app.ingestion.privacy import (
    active_withdrawal_marker_key,
    compute_login_marker_hmac,
    compute_marker_key_fingerprint,
    extract_github_user_id,
    normalize_login_for_marker,
    verify_marker_key_fingerprint_compatibility,
)
from app.metrics.cache import invalidate_dashboard_cache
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
    WithdrawalLoginMarker,
    utcnow,
)

RAW_RETENTION_DAYS = 30
PULSE_RETENTION_DAYS = 90
AGGREGATE_RETENTION_DAYS = 365
METADATA_ANONYMIZE_DAYS = 365
INGESTION_CONSENT_SCOPE = SCOPE_INGESTION
_WEBHOOK_EVIDENCE_EVENT_TYPES = (
    "issues",
    "pull_request",
)
_BACKFILL_EVIDENCE_EVENT_TYPES = (
    "backfill.issue",
    "backfill.pull_request",
    "backfill.review",
    "backfill.comment",
    "backfill.commit",
)
_PURGE_EVIDENCE_KEY_CHUNK_SIZE = 500
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _RoleOwner:
    github_id: int
    login: str


@dataclass(frozen=True)
class _AssigneeEvidence:
    member_counts: Counter[str]
    other_counts: Counter[str]


@dataclass
class _MemberRawEvidence:
    member_github_id: int
    issue_authors: dict[tuple[uuid.UUID, int], _RoleOwner] = field(default_factory=dict)
    issue_closers: dict[tuple[uuid.UUID, int], _RoleOwner] = field(default_factory=dict)
    issue_assignees: dict[tuple[uuid.UUID, int], _AssigneeEvidence] = field(default_factory=dict)
    pr_authors: dict[tuple[uuid.UUID, int], _RoleOwner] = field(default_factory=dict)
    review_reviewers: dict[tuple[uuid.UUID, int], _RoleOwner] = field(default_factory=dict)
    comment_authors: dict[tuple[uuid.UUID, int], _RoleOwner] = field(default_factory=dict)
    commit_authors: dict[tuple[uuid.UUID, str], _RoleOwner] = field(default_factory=dict)

    def has_trusted_member_evidence(self) -> bool:
        return bool(
            self.issue_keys_for_member()
            or self.keys_for_role(self.pr_authors)
            or self.keys_for_role(self.review_reviewers)
            or self.keys_for_role(self.comment_authors)
            or self.keys_for_role(self.commit_authors)
        )

    def issue_keys_for_member(self) -> set[tuple[uuid.UUID, int]]:
        keys: set[tuple[uuid.UUID, int]] = set()
        for key, owner in self.issue_authors.items():
            if owner.github_id == self.member_github_id:
                keys.add(key)
        for key, owner in self.issue_closers.items():
            if owner.github_id == self.member_github_id:
                keys.add(key)
        for key, assignee_ev in self.issue_assignees.items():
            if assignee_ev.member_counts:
                keys.add(key)
        return keys

    def keys_for_role(
        self, mapping: dict[tuple[uuid.UUID, Any], _RoleOwner]
    ) -> set[tuple[uuid.UUID, Any]]:
        return {key for key, owner in mapping.items() if owner.github_id == self.member_github_id}


def _norm_evidence_login(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    return cleaned or None


def _is_valid_entity_int_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _record_single_role(
    mapping: dict[tuple[uuid.UUID, Any], _RoleOwner],
    key: tuple[uuid.UUID, Any],
    actor: Any,
    *,
    pop_if_missing: bool = False,
) -> None:
    gh_id = extract_github_user_id(actor)
    if gh_id is None:
        if pop_if_missing:
            mapping.pop(key, None)
        return
    norm_login = _norm_evidence_login(actor.get("login")) or ""
    mapping[key] = _RoleOwner(github_id=gh_id, login=norm_login)


def _record_assignees(
    mapping: dict[tuple[uuid.UUID, int], _AssigneeEvidence],
    key: tuple[uuid.UUID, int],
    raw_assignees: Any,
    member_github_id: int,
) -> None:
    if not isinstance(raw_assignees, list):
        return
    member_counts: Counter[str] = Counter()
    other_counts: Counter[str] = Counter()
    for entry in raw_assignees:
        if not isinstance(entry, dict):
            continue
        norm_login = _norm_evidence_login(entry.get("login"))
        if norm_login is None:
            continue
        gh_id = extract_github_user_id(entry)
        if gh_id == member_github_id:
            member_counts[norm_login] += 1
        else:
            other_counts[norm_login] += 1
    mapping[key] = _AssigneeEvidence(member_counts=member_counts, other_counts=other_counts)


def _collect_member_raw_evidence(
    session: Session, *, tenant_id: uuid.UUID, member_github_id: int
) -> _MemberRawEvidence:
    """Collect tenant-scoped trusted per-role GitHub IDs from surviving RawEvents.

    Called strictly under the existing Tenant -> Member lock scope. Never
    infers ownership from logins, display names, or HMAC markers.
    """
    evidence = _MemberRawEvidence(member_github_id=member_github_id)
    if not _is_valid_entity_int_id(member_github_id) or member_github_id <= 0:
        return evidence

    rows = session.exec(
        select(RawEvent.repo_id, RawEvent.event_type, RawEvent.payload_json)
        .where(
            RawEvent.tenant_id == tenant_id,
            cast(Any, RawEvent.repo_id).is_not(None),
            or_(
                cast(Any, RawEvent.event_type).in_(_BACKFILL_EVIDENCE_EVENT_TYPES),
                and_(
                    cast(Any, RawEvent.event_type).in_(_WEBHOOK_EVIDENCE_EVENT_TYPES),
                    cast(Any, RawEvent.processed_at).is_not(None),
                ),
            ),
        )
        .order_by(
            func.coalesce(
                cast(Any, RawEvent.processed_at),
                cast(Any, RawEvent.received_at),
            ).asc(),
            cast(Any, RawEvent.id).asc(),
        )
        .execution_options(populate_existing=True)
    ).all()
    if not rows:
        return evidence

    for repo_id, event_type, payload_json in rows:
        if repo_id is None or not isinstance(payload_json, dict):
            continue
        if event_type == "issues":
            issue = payload_json.get("issue")
            if (
                not isinstance(issue, dict)
                or "pull_request" in issue
                or not _is_valid_entity_int_id(issue.get("id"))
            ):
                continue
            issue_key = (repo_id, int(issue["id"]))
            if "user" in issue:
                _record_single_role(
                    evidence.issue_authors,
                    issue_key,
                    issue.get("user"),
                    pop_if_missing=True,
                )
            action = str(payload_json.get("action") or "")
            if action == "closed":
                if "sender" in payload_json:
                    _record_single_role(
                        evidence.issue_closers,
                        issue_key,
                        payload_json.get("sender"),
                        pop_if_missing=True,
                    )
                elif "closed_by" in issue:
                    _record_single_role(
                        evidence.issue_closers,
                        issue_key,
                        issue.get("closed_by"),
                        pop_if_missing=True,
                    )
            elif action == "reopened":
                evidence.issue_closers.pop(issue_key, None)
            elif isinstance(issue.get("closed_by"), dict):
                _record_single_role(
                    evidence.issue_closers,
                    issue_key,
                    issue["closed_by"],
                    pop_if_missing=True,
                )
            if "assignees" in issue:
                _record_assignees(
                    evidence.issue_assignees,
                    issue_key,
                    issue.get("assignees"),
                    member_github_id,
                )
        elif event_type == "backfill.issue":
            if not _is_valid_entity_int_id(payload_json.get("id")):
                continue
            issue_key = (repo_id, int(payload_json["id"]))
            if "user" in payload_json:
                _record_single_role(
                    evidence.issue_authors,
                    issue_key,
                    payload_json.get("user"),
                    pop_if_missing=True,
                )
            closed_by = payload_json.get("closed_by")
            # `_upsert_issue` only writes `closed_by_login` from non-redacted
            # backfill items when `normalizer._login(closed_by)` is truthy;
            # null, empty, and ID-only objects leave the prior closer intact.
            if isinstance(closed_by, dict) and closed_by.get("login"):
                _record_single_role(
                    evidence.issue_closers,
                    issue_key,
                    closed_by,
                    pop_if_missing=True,
                )
            if "assignees" in payload_json:
                _record_assignees(
                    evidence.issue_assignees,
                    issue_key,
                    payload_json.get("assignees"),
                    member_github_id,
                )
        elif event_type == "pull_request":
            pr = payload_json.get("pull_request")
            if isinstance(pr, dict) and _is_valid_entity_int_id(pr.get("id")) and "user" in pr:
                _record_single_role(
                    evidence.pr_authors,
                    (repo_id, int(pr["id"])),
                    pr.get("user"),
                    pop_if_missing=True,
                )
        elif event_type == "backfill.pull_request":
            if _is_valid_entity_int_id(payload_json.get("id")) and "user" in payload_json:
                _record_single_role(
                    evidence.pr_authors,
                    (repo_id, int(payload_json["id"])),
                    payload_json.get("user"),
                    pop_if_missing=True,
                )
        elif event_type == "backfill.review":
            if _is_valid_entity_int_id(payload_json.get("id")) and "user" in payload_json:
                _record_single_role(
                    evidence.review_reviewers,
                    (repo_id, int(payload_json["id"])),
                    payload_json.get("user"),
                    pop_if_missing=True,
                )
        elif event_type == "backfill.comment":
            if _is_valid_entity_int_id(payload_json.get("id")) and "user" in payload_json:
                _record_single_role(
                    evidence.comment_authors,
                    (repo_id, int(payload_json["id"])),
                    payload_json.get("user"),
                    pop_if_missing=True,
                )
        elif event_type == "backfill.commit":
            sha = payload_json.get("sha")
            if isinstance(sha, str) and sha and "author" in payload_json:
                _record_single_role(
                    evidence.commit_authors,
                    (repo_id, sha[:64]),
                    payload_json.get("author"),
                )
    return evidence


def _should_clear_single_role(
    owner: _RoleOwner | None,
    current_login: str | None,
    *,
    member_github_id: int,
    legacy_login: str | None,
) -> bool:
    if not current_login:
        return False
    if owner is not None:
        return (
            owner.github_id == member_github_id
            and _norm_evidence_login(current_login) == owner.login
        )
    return legacy_login is not None and current_login == legacy_login


def _filter_assignee_logins(
    current_assignees: list[str],
    assignee_ev: _AssigneeEvidence | None,
    *,
    legacy_login: str | None,
) -> list[str]:
    if not current_assignees:
        return current_assignees
    if assignee_ev is not None:
        if not assignee_ev.member_counts:
            return current_assignees
        current_counts = Counter(
            norm for entry in current_assignees if (norm := _norm_evidence_login(entry))
        )
        removable: dict[str, int] = {}
        for norm_login, member_count in assignee_ev.member_counts.items():
            other_count = assignee_ev.other_counts.get(norm_login, 0)
            allowed_remove = min(
                member_count,
                max(0, current_counts.get(norm_login, 0) - other_count),
            )
            if allowed_remove > 0:
                removable[norm_login] = allowed_remove
        if not removable:
            return current_assignees
        kept: list[str] = []
        for entry in current_assignees:
            norm = _norm_evidence_login(entry)
            if norm is not None and removable.get(norm, 0) > 0:
                removable[norm] -= 1
                continue
            kept.append(entry)
        return kept
    if legacy_login is not None and legacy_login in current_assignees:
        return [entry for entry in current_assignees if entry != legacy_login]
    return current_assignees


def _anonymize_member_activity(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    member_github_id: int,
    legacy_login: str | None,
    evidence: _MemberRawEvidence,
) -> int:
    """Clear withdrawn member logins using trusted per-role RawEvent evidence.

    When ``legacy_login`` is ``None`` (repeat withdrawal on an already
    anonymized placeholder member), only rows proven to belong to
    ``member_github_id`` via surviving tenant-scoped ``RawEvent`` payloads are
    cleared. When ``legacy_login`` is present (first withdrawal), trusted
    ``RawEvent`` owners still take precedence so external accounts sharing the
    same login are preserved.
    """
    anonymized = 0

    issue_keys = sorted(evidence.issue_keys_for_member())
    issue_rows: dict[uuid.UUID, Issue] = {}
    if legacy_login is not None:
        for row in session.exec(
            select(Issue)
            .where(Issue.tenant_id == tenant_id)
            .order_by(cast(Any, Issue.id).asc())
            .execution_options(populate_existing=True)
        ).all():
            issue_rows[row.id] = row
    elif issue_keys:
        for offset in range(0, len(issue_keys), _PURGE_EVIDENCE_KEY_CHUNK_SIZE):
            chunk = issue_keys[offset : offset + _PURGE_EVIDENCE_KEY_CHUNK_SIZE]
            for row in session.exec(
                select(Issue)
                .where(
                    Issue.tenant_id == tenant_id,
                    or_(
                        *(
                            and_(
                                cast(Any, Issue.repo_id) == repo_id,
                                cast(Any, Issue.github_id) == gh_id,
                            )
                            for repo_id, gh_id in chunk
                        )
                    ),
                )
                .order_by(cast(Any, Issue.id).asc())
                .execution_options(populate_existing=True)
            ).all():
                issue_rows[row.id] = row

    touched_issues = 0
    for issue_id in sorted(issue_rows):
        issue = issue_rows[issue_id]
        key = (issue.repo_id, issue.github_id)
        changed = False
        if _should_clear_single_role(
            evidence.issue_authors.get(key),
            issue.author_login,
            member_github_id=member_github_id,
            legacy_login=legacy_login,
        ):
            issue.author_login = None
            changed = True
        if _should_clear_single_role(
            evidence.issue_closers.get(key),
            issue.closed_by_login,
            member_github_id=member_github_id,
            legacy_login=legacy_login,
        ):
            issue.closed_by_login = None
            changed = True
        current_assignees = list(issue.assignee_logins or [])
        filtered_assignees = _filter_assignee_logins(
            current_assignees,
            evidence.issue_assignees.get(key),
            legacy_login=legacy_login,
        )
        if filtered_assignees != current_assignees:
            issue.assignee_logins = filtered_assignees
            changed = True
        if changed:
            session.add(issue)
            touched_issues += 1
    if touched_issues:
        session.flush()
    anonymized += touched_issues

    for model, login_attr, key_attr, role_map in (
        (PullRequest, "author_login", "github_id", evidence.pr_authors),
        (Review, "reviewer_login", "github_id", evidence.review_reviewers),
        (Comment, "author_login", "github_id", evidence.comment_authors),
        (Commit, "author_login", "sha", evidence.commit_authors),
    ):
        member_keys = sorted(evidence.keys_for_role(role_map))
        rows_by_id: dict[uuid.UUID, Any] = {}
        pr_repo_by_id: dict[uuid.UUID, uuid.UUID] = {}
        if model is Review and role_map:
            pr_repo_by_id = dict(
                session.exec(
                    select(PullRequest.id, PullRequest.repo_id).where(
                        PullRequest.tenant_id == tenant_id
                    )
                ).all()
            )
        if legacy_login is not None:
            for item in session.exec(
                select(model)
                .where(
                    cast(Any, model.tenant_id) == tenant_id,
                    getattr(model, login_attr) == legacy_login,
                )
                .order_by(cast(Any, model.id).asc())
                .execution_options(populate_existing=True)
            ).all():
                rows_by_id[cast(Any, item).id] = item
        elif member_keys:
            if model is Review:
                target_prs = [
                    pr_id
                    for pr_id, repo_id in pr_repo_by_id.items()
                    if any(rk == repo_id for rk, _ in member_keys)
                ]
                gh_ids = sorted({gh_id for _, gh_id in member_keys})
                if target_prs and gh_ids:
                    for item in session.exec(
                        select(Review)
                        .where(
                            Review.tenant_id == tenant_id,
                            cast(Any, Review.pr_id).in_(target_prs),
                            cast(Any, Review.github_id).in_(gh_ids),
                        )
                        .order_by(cast(Any, Review.id).asc())
                        .execution_options(populate_existing=True)
                    ).all():
                        rows_by_id[item.id] = item
            else:
                for offset in range(0, len(member_keys), _PURGE_EVIDENCE_KEY_CHUNK_SIZE):
                    chunk = member_keys[offset : offset + _PURGE_EVIDENCE_KEY_CHUNK_SIZE]
                    for item in session.exec(
                        select(model)
                        .where(
                            cast(Any, model.tenant_id) == tenant_id,
                            or_(
                                *(
                                    and_(
                                        cast(Any, model).repo_id == repo_id,
                                        cast(Any, getattr(model, key_attr)) == entity_key,
                                    )
                                    for repo_id, entity_key in chunk
                                )
                            ),
                        )
                        .order_by(cast(Any, model.id).asc())
                        .execution_options(populate_existing=True)
                    ).all():
                        rows_by_id[cast(Any, item).id] = item

        touched = 0
        for item_id in sorted(rows_by_id):
            item = rows_by_id[item_id]
            repo_id = (
                pr_repo_by_id.get(item.pr_id) if model is Review else getattr(item, "repo_id", None)
            )
            owner = (
                role_map.get((repo_id, getattr(item, key_attr))) if repo_id is not None else None
            )
            if _should_clear_single_role(
                owner,
                getattr(item, login_attr),
                member_github_id=member_github_id,
                legacy_login=legacy_login,
            ):
                setattr(item, login_attr, None)
                session.add(item)
                touched += 1
        if touched:
            session.flush()
        anonymized += touched
    return anonymized


def _withdrawn_login(member_id: uuid.UUID) -> str:
    digest = hashlib.sha256(str(member_id).encode()).hexdigest()[:12]
    return f"withdrawn-{digest}"


def _consents_columns(session: Session) -> set[str]:
    """Return actual column names present on the database ``consents`` table."""
    return {col["name"] for col in inspect(session.connection()).get_columns("consents")}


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
            scope == INGESTION_CONSENT_SCOPE and withdrawn_at is not None and purged_at is None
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
            (tenant_id, member_id, r["consent_version"]) in active_ingestion_keys for r in m_rows
        )
        if has_active_regrant:
            with_active_regrant += 1
        default_rows = [r for r in m_rows if r["consent_version"] == CONSENT_VERSION]
        pending_rows = [r for r in default_rows if r["purged_at"] is None]
        if not pending_rows:
            continue
        ordinary_pending = [r for r in pending_rows if not r["legacy_unreconciled"]]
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
        blockers["invalid_purged_without_withdrawn"] = counts["invalid_purged_without_withdrawn"]
    if counts["invalid_legacy_unreconciled_state"] > 0:
        blockers["invalid_legacy_unreconciled_state"] = counts["invalid_legacy_unreconciled_state"]
    if counts["schema_has_legacy_unreconciled"] == 1:
        if counts["legacy_unreconciled_rows"] > 0:
            blockers["legacy_unreconciled_rows"] = counts["legacy_unreconciled_rows"]
    else:
        if counts["ambiguous_inactive_or_unverified"] > 0:
            blockers["ambiguous_inactive_or_unverified"] = counts[
                "ambiguous_inactive_or_unverified"
            ]
        if counts["multiple_pending_rows_members"] > 0:
            blockers["multiple_pending_rows_members"] = counts["multiple_pending_rows_members"]
    return {
        "status": "blocked" if blockers else "pass",
        "schema_has_purged_at": bool(counts["schema_has_purged_at"]),
        "schema_has_legacy_unreconciled": bool(counts["schema_has_legacy_unreconciled"]),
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

    try:
        lock_tenants(session, [tenant_id])
        member = lock_member(session, tenant_id, consent.member_id)
    except Exception:
        session.rollback()
        raise
    if member is None:
        session.rollback()
        raise ValueError("member not found in tenant")

    # Reload consent under the tenant+member lock so concurrent writers cannot race.
    consent = session.exec(
        select(Consent)
        .where(Consent.id == consent_id, Consent.tenant_id == tenant_id)
        .execution_options(populate_existing=True)
    ).first()
    if consent is None:
        session.rollback()
        raise ValueError("consent not found in tenant")
    if consent.scope_item != INGESTION_CONSENT_SCOPE:
        session.rollback()
        raise ValueError("reconciliation applies only to ingestion consents")
    if consent.withdrawn_at is None:
        session.rollback()
        raise ValueError("cannot reconcile an active ingestion grant")
    if consent.purged_at is not None:
        cid_str = str(consent.id)
        session.rollback()
        return {"status": "skipped_already_purged", "consent_id": cid_str}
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
                cid_str = str(consent.id)
                session.rollback()
                return {
                    "status": "skipped_already_confirmed",
                    "consent_id": cid_str,
                }
        session.rollback()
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
            session.rollback()
            raise ValueError("confirm_superseded requires an active ingestion re-grant")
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
                _locked=True,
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
                invalidate_dashboard_cache(tenant_id)
            else:
                cid_str = str(consent.id)
                session.rollback()
                return {"status": status, "consent_id": cid_str, **counts}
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


def _count_unresolved_legacy_withdrawals(session: Session) -> int:
    """Count unresolved legacy ingestion withdrawals without PII or locks."""
    return int(
        session.exec(
            select(func.count())
            .select_from(Consent)
            .where(
                Consent.scope_item == INGESTION_CONSENT_SCOPE,
                Consent.withdrawn_at != None,
                Consent.purged_at == None,
                Consent.legacy_unreconciled == True,
            )
        ).one()
    )


def _log_unresolved_legacy_withdrawals(count: int) -> None:
    if count > 0:
        logger.warning(
            "retention sweep skipped %d ambiguous legacy withdrawal(s)",
            count,
        )


def _discover_retention_work(
    session: Session,
    *,
    raw_cutoff: datetime,
    pulse_cutoff: datetime,
    agg_cutoff: Any,
    finding_cutoff: datetime,
    meta_cutoff: datetime,
) -> tuple[list[uuid.UUID], list[tuple[uuid.UUID, uuid.UUID]]]:
    """Read-only discovery of due tenants and pending withdrawal candidates."""
    purge_candidates = sorted(
        {
            (tenant_id, member_id)
            for tenant_id, member_id in session.exec(
                select(Consent.tenant_id, Consent.member_id)
                .where(
                    Consent.scope_item == INGESTION_CONSENT_SCOPE,
                    Consent.withdrawn_at != None,
                    Consent.purged_at == None,
                    Consent.legacy_unreconciled == False,
                )
                .distinct()
            ).all()
        }
    )
    tenant_ids: set[uuid.UUID] = {tenant_id for tenant_id, _ in purge_candidates}
    queries = (
        select(RawEvent.tenant_id).where(cast(Any, RawEvent.received_at) < raw_cutoff).distinct(),
        select(PulseResponse.tenant_id)
        .where(cast(Any, PulseResponse.created_at) < pulse_cutoff)
        .distinct(),
        select(MetricDaily.tenant_id).where(MetricDaily.date < agg_cutoff).distinct(),
        select(Summary.tenant_id).where(Summary.period_end < agg_cutoff).distinct(),
        select(Finding.tenant_id)
        .where(
            Finding.deleted_at == None,
            cast(Any, Finding.detected_at) < finding_cutoff,
        )
        .distinct(),
        select(Issue.tenant_id)
        .where(
            cast(Any, Issue.author_login).is_not(None),
            cast(Any, Issue.created_at) < meta_cutoff,
        )
        .distinct(),
        select(Issue.tenant_id)
        .where(
            cast(Any, Issue.closed_by_login).is_not(None),
            cast(Any, Issue.created_at) < meta_cutoff,
        )
        .distinct(),
        select(PullRequest.tenant_id)
        .where(
            cast(Any, PullRequest.author_login).is_not(None),
            cast(Any, PullRequest.created_at) < meta_cutoff,
        )
        .distinct(),
        select(Review.tenant_id)
        .where(
            cast(Any, Review.reviewer_login).is_not(None),
            cast(Any, Review.submitted_at) < meta_cutoff,
        )
        .distinct(),
        select(Comment.tenant_id)
        .where(
            cast(Any, Comment.author_login).is_not(None),
            cast(Any, Comment.created_at) < meta_cutoff,
        )
        .distinct(),
        select(Commit.tenant_id)
        .where(
            cast(Any, Commit.author_login).is_not(None),
            cast(Any, Commit.committed_at) < meta_cutoff,
        )
        .distinct(),
    )
    for stmt in queries:
        tenant_ids.update(session.exec(stmt).all())
    for tid, assignees in session.exec(
        select(Issue.tenant_id, Issue.assignee_logins).where(
            cast(Any, Issue.created_at) < meta_cutoff
        )
    ).all():
        if assignees:
            tenant_ids.add(tid)
    return sorted(tenant_ids), purge_candidates


def _purge_withdrawn_ingestion_members(
    session: Session,
    *,
    locked_member_keys: set[tuple[uuid.UUID, uuid.UUID]] | None = None,
    deferred_audits: list[tuple[uuid.UUID, str, dict[str, Any]]] | None = None,
) -> int:
    """24h backstop: purge members with ordinary pending withdrawn ingestion rows.

    Uses ``ix_consents_pending_ingestion_purge`` (excluding unresolved
    ``legacy_unreconciled`` rows) rather than ``Member.active`` so cycle-2
    withdrawals by inactive members execute without touching unresolved legacy
    history or re-running already-purged generations.

    When called from ``run_retention``, ``locked_member_keys`` restricts
    execution to the ``(tenant_id, member_id)`` pairs already locked upfront,
    and ``deferred_audits`` collects purge audit payloads so tenant advisory
    locks are acquired only after all row locks and DML finish.
    """
    if locked_member_keys is None:
        _log_unresolved_legacy_withdrawals(_count_unresolved_legacy_withdrawals(session))
        candidates = sorted(
            {
                (tenant_id, member_id)
                for tenant_id, member_id in session.exec(
                    select(Consent.tenant_id, Consent.member_id)
                    .where(
                        Consent.scope_item == INGESTION_CONSENT_SCOPE,
                        Consent.withdrawn_at != None,
                        Consent.purged_at == None,
                        Consent.legacy_unreconciled == False,
                    )
                    .distinct()
                ).all()
            }
        )
    else:
        candidates = sorted(locked_member_keys)
    purged = 0
    for tenant_id, member_id in candidates:
        if (
            ingestion_purge_eligibility(session, tenant_id, member_id, allow_multiple_pending=True)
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
            deferred_audits=deferred_audits,
            _locked=locked_member_keys is not None,
        )
        if status == "purged":
            purged += 1
    return purged


def _anonymize_logins(
    session: Session,
    model: type[Any],
    login_attr: str,
    time_attr: str,
    cutoff: datetime,
    *,
    tenant_ids: list[uuid.UUID] | None = None,
) -> int:
    login_column = getattr(model, login_attr)
    time_column = getattr(model, time_attr)
    stmt = (
        select(model)
        .where(login_column.is_not(None), time_column < cutoff)
        .order_by(cast(Any, model.id).asc())
        .execution_options(populate_existing=True)
    )
    if tenant_ids is not None:
        stmt = stmt.where(cast(Any, model.tenant_id).in_(tenant_ids))
    rows = session.exec(stmt).all()
    for row in rows:
        setattr(row, login_attr, None)
        session.add(row)
    if rows:
        session.flush()
    return len(rows)


def _clear_issue_assignees(
    session: Session,
    cutoff: datetime,
    *,
    tenant_ids: list[uuid.UUID] | None = None,
) -> int:
    stmt = (
        select(Issue)
        .where(cast(Any, Issue.created_at) < cutoff)
        .order_by(cast(Any, Issue.id).asc())
        .execution_options(populate_existing=True)
    )
    if tenant_ids is not None:
        stmt = stmt.where(cast(Any, Issue.tenant_id).in_(tenant_ids))
    rows = session.exec(stmt).all()
    cleared = 0
    for row in rows:
        if row.assignee_logins:
            row.assignee_logins = []
            session.add(row)
            cleared += 1
    if cleared:
        session.flush()
    return cleared


def run_retention(session: Session, *, now: datetime | None = None) -> dict[str, int]:
    """Apply all retention rules atomically in one transaction.

    Global lock order:
    1. Affected ``Tenant`` rows (``FOR NO KEY UPDATE``, ascending id).
    2. Candidate ``Member`` rows (``FOR UPDATE``, ascending ``(tenant_id, id)``).
    3. Retention DML and member purges (deterministic ``id ASC`` per model).
    4. Tenant audit advisory locks and appends (ascending ``tenant_id``).

    Acquiring all required tenant and member locks before any DML or audit
    write prevents deadlock inversions against concurrent consent re-grants.
    """
    current = now or utcnow()
    raw_cutoff = current - timedelta(days=RAW_RETENTION_DAYS)
    pulse_cutoff = current - timedelta(days=PULSE_RETENTION_DAYS)
    agg_cutoff = (current - timedelta(days=AGGREGATE_RETENTION_DAYS)).date()
    finding_cutoff = current - timedelta(days=AGGREGATE_RETENTION_DAYS)
    meta_cutoff = current - timedelta(days=METADATA_ANONYMIZE_DAYS)

    zero_counts = {
        "raw_events_deleted": 0,
        "pulse_deleted": 0,
        "metrics_daily_deleted": 0,
        "summaries_deleted": 0,
        "findings_soft_deleted": 0,
        "logins_anonymized": 0,
        "members_purged": 0,
    }

    try:
        unresolved_legacy_count = _count_unresolved_legacy_withdrawals(session)
        sweep_tenant_ids, purge_candidates = _discover_retention_work(
            session,
            raw_cutoff=raw_cutoff,
            pulse_cutoff=pulse_cutoff,
            agg_cutoff=agg_cutoff,
            finding_cutoff=finding_cutoff,
            meta_cutoff=meta_cutoff,
        )
        if not sweep_tenant_ids:
            session.rollback()
            _log_unresolved_legacy_withdrawals(unresolved_legacy_count)
            return zero_counts

        locked_tenant_ids = lock_tenants(session, sweep_tenant_ids)
        if not locked_tenant_ids:
            session.rollback()
            _log_unresolved_legacy_withdrawals(unresolved_legacy_count)
            return zero_counts
        locked_tenant_set = set(locked_tenant_ids)
        scoped_candidates = [
            (tenant_id, member_id)
            for tenant_id, member_id in purge_candidates
            if tenant_id in locked_tenant_set
        ]
        locked_members = lock_members_in_order(session, scoped_candidates)
        locked_member_keys = {(member.tenant_id, member.id) for member in locked_members}

        affected_tenants: set[uuid.UUID] = set()

        def _track(rows: Any) -> None:
            for row in rows:
                affected_tenants.add(row.tenant_id)

        raw_rows = session.exec(
            select(RawEvent)
            .where(
                cast(Any, RawEvent.tenant_id).in_(locked_tenant_ids),
                cast(Any, RawEvent.received_at) < raw_cutoff,
            )
            .order_by(cast(Any, RawEvent.id).asc())
            .execution_options(populate_existing=True)
        ).all()
        _track(raw_rows)
        for raw_row in raw_rows:
            session.delete(raw_row)
        if raw_rows:
            session.flush()

        pulse_rows = session.exec(
            select(PulseResponse)
            .where(
                cast(Any, PulseResponse.tenant_id).in_(locked_tenant_ids),
                cast(Any, PulseResponse.created_at) < pulse_cutoff,
            )
            .order_by(cast(Any, PulseResponse.id).asc())
            .execution_options(populate_existing=True)
        ).all()
        _track(pulse_rows)
        for pulse_row in pulse_rows:
            session.delete(pulse_row)
        if pulse_rows:
            session.flush()

        metric_rows = session.exec(
            select(MetricDaily)
            .where(
                cast(Any, MetricDaily.tenant_id).in_(locked_tenant_ids),
                MetricDaily.date < agg_cutoff,
            )
            .order_by(cast(Any, MetricDaily.id).asc())
            .execution_options(populate_existing=True)
        ).all()
        _track(metric_rows)
        for metric_row in metric_rows:
            session.delete(metric_row)
        if metric_rows:
            session.flush()

        summary_rows = session.exec(
            select(Summary)
            .where(
                cast(Any, Summary.tenant_id).in_(locked_tenant_ids),
                Summary.period_end < agg_cutoff,
            )
            .order_by(cast(Any, Summary.id).asc())
            .execution_options(populate_existing=True)
        ).all()
        _track(summary_rows)
        for summary_row in summary_rows:
            session.delete(summary_row)
        if summary_rows:
            session.flush()

        findings = session.exec(
            select(Finding)
            .where(
                cast(Any, Finding.tenant_id).in_(locked_tenant_ids),
                Finding.deleted_at == None,
                cast(Any, Finding.detected_at) < finding_cutoff,
            )
            .order_by(cast(Any, Finding.id).asc())
            .execution_options(populate_existing=True)
        ).all()
        _track(findings)
        for finding in findings:
            finding.deleted_at = current
            session.add(finding)
        if findings:
            session.flush()

        # Run withdrawal purges before 1-year login anonymization and defer
        # all audit writes until after every row mutation finishes.
        pending_purge_audits: list[tuple[uuid.UUID, str, dict[str, Any]]] = []
        purged_members = _purge_withdrawn_ingestion_members(
            session,
            locked_member_keys=locked_member_keys,
            deferred_audits=pending_purge_audits,
        )

        anonymized = 0
        anonymized += _anonymize_logins(
            session,
            Issue,
            "author_login",
            "created_at",
            meta_cutoff,
            tenant_ids=locked_tenant_ids,
        )
        anonymized += _anonymize_logins(
            session,
            Issue,
            "closed_by_login",
            "created_at",
            meta_cutoff,
            tenant_ids=locked_tenant_ids,
        )
        anonymized += _clear_issue_assignees(
            session,
            meta_cutoff,
            tenant_ids=locked_tenant_ids,
        )
        anonymized += _anonymize_logins(
            session,
            PullRequest,
            "author_login",
            "created_at",
            meta_cutoff,
            tenant_ids=locked_tenant_ids,
        )
        anonymized += _anonymize_logins(
            session,
            Review,
            "reviewer_login",
            "submitted_at",
            meta_cutoff,
            tenant_ids=locked_tenant_ids,
        )
        anonymized += _anonymize_logins(
            session,
            Comment,
            "author_login",
            "created_at",
            meta_cutoff,
            tenant_ids=locked_tenant_ids,
        )
        anonymized += _anonymize_logins(
            session,
            Commit,
            "author_login",
            "committed_at",
            meta_cutoff,
            tenant_ids=locked_tenant_ids,
        )

        counts = {
            "raw_events_deleted": len(raw_rows),
            "pulse_deleted": len(pulse_rows),
            "metrics_daily_deleted": len(metric_rows),
            "summaries_deleted": len(summary_rows),
            "findings_soft_deleted": len(findings),
            "logins_anonymized": anonymized,
            "members_purged": purged_members,
        }

        audits_by_tenant: dict[uuid.UUID, list[tuple[str, dict[str, Any]]]] = {}
        for tenant_id, resource, payload in pending_purge_audits:
            audits_by_tenant.setdefault(tenant_id, []).append((resource, payload))
        audit_tenant_ids = sorted(affected_tenants | set(audits_by_tenant), key=str)
        if audit_tenant_ids:
            audit = AuditService()
            for tenant_id in audit_tenant_ids:
                for resource, payload in audits_by_tenant.get(tenant_id, ()):
                    audit.append(
                        session,
                        tenant_id=tenant_id,
                        actor_id="system:retention",
                        action="member.personal_data_purged",
                        resource=resource,
                        request_payload=payload,
                    )
                if tenant_id in affected_tenants:
                    audit.append(
                        session,
                        tenant_id=tenant_id,
                        actor_id="system:retention",
                        action="retention.run",
                        resource="retention",
                        request_payload={"run_at": current.isoformat()},
                    )

        session.commit()
        for tenant_id in {tenant_id for tenant_id, _, _ in pending_purge_audits}:
            invalidate_dashboard_cache(tenant_id)
        _log_unresolved_legacy_withdrawals(unresolved_legacy_count)
        return counts
    except Exception:
        session.rollback()
        raise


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
    keys = {respondent_key_for(member_id, row.week_start) for row in tenant_pulse_rows}
    if not keys:
        return 0
    doomed = [row for row in tenant_pulse_rows if row.respondent_key in keys]
    for row in doomed:
        session.delete(row)
    session.flush()
    return len(doomed)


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
    deferred_audits: list[tuple[uuid.UUID, str, dict[str, Any]]] | None = None,
    _locked: bool = False,
) -> tuple[str, dict[str, int]]:
    """Run an ADR-013 member purge under deterministic tenant and member locks.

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

    Passing ``deferred_audits`` requires ``commit=False`` so a caller cannot
    commit a purge before its deferred audit record is persisted.
    """
    if deferred_audits is not None and commit:
        raise ValueError("deferred_audits requires commit=False")

    zero_counts = {
        "pulse_deleted": 0,
        "logins_anonymized": 0,
        "consents_withdrawn": 0,
    }
    try:
        if _locked:
            member = session.exec(
                select(Member)
                .where(Member.id == member_id, Member.tenant_id == tenant_id)
                .execution_options(populate_existing=True)
            ).first()
        else:
            lock_tenants(session, [tenant_id])
            member = lock_member(session, tenant_id, member_id)
        if member is None:
            if commit:
                session.rollback()
            raise ValueError("member not found in tenant")

        consent_scoped = require_withdrawn_ingestion or expected_withdrawn_consent_id is not None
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
                if commit:
                    session.rollback()
                return "skipped_regranted", zero_counts
            if eligibility == "already_purged":
                if commit:
                    session.rollback()
                return "skipped_already_purged", zero_counts
            if eligibility == "ambiguous_legacy":
                if commit:
                    session.rollback()
                return "skipped_ambiguous_legacy", zero_counts
            if eligibility == "ambiguous":
                if commit:
                    session.rollback()
                return "skipped_ambiguous", zero_counts
            if eligibility != "withdrawn":
                if commit:
                    session.rollback()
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
                .order_by(cast(Any, Consent.id).asc())
                .execution_options(populate_existing=True)
            ).all()
        )

        withdrawn_login = _withdrawn_login(member_id)
        tenant_pulse_rows = session.exec(
            select(PulseResponse)
            .where(PulseResponse.tenant_id == tenant_id)
            .order_by(cast(Any, PulseResponse.id).asc())
            .execution_options(populate_existing=True)
        ).all()
        keys = {respondent_key_for(member_id, row.week_start) for row in tenant_pulse_rows}
        doomed = [row for row in tenant_pulse_rows if row.respondent_key in keys]
        consents = list(
            session.exec(
                select(Consent)
                .where(
                    Consent.tenant_id == tenant_id,
                    Consent.member_id == member_id,
                    Consent.withdrawn_at == None,
                )
                .order_by(cast(Any, Consent.id).asc())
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
            if commit:
                session.rollback()
            return "skipped_already_purged", zero_counts

        login = member.login
        # Fail fast BEFORE any Pulse/activity/Consent/Member mutation so a
        # missing, invalid, or mismatched HMAC key leaves pending state clean.
        # Placeholder logins never produce withdrawal markers.
        norm_marker_login = normalize_login_for_marker(login)
        marker_key_id: str | None = None
        marker_fingerprint: str | None = None
        marker_digest: str | None = None
        if norm_marker_login is not None:
            marker_key_id, marker_key_bytes = active_withdrawal_marker_key()
            marker_fingerprint = compute_marker_key_fingerprint(marker_key_bytes)
            # Lock order: Tenant -> Member -> marker key registry advisory lock
            # -> DML -> per-tenant audit advisory lock.
            verify_marker_key_fingerprint_compatibility(
                session,
                key_id=marker_key_id,
                key_fingerprint=marker_fingerprint,
                acquire_lock=True,
            )
            marker_digest = compute_login_marker_hmac(
                marker_key_bytes, tenant_id, norm_marker_login
            )

        pulse_deleted = 0
        if doomed:
            for row in doomed:
                session.delete(row)
            pulse_deleted = len(doomed)
            session.flush()

        evidence = _collect_member_raw_evidence(
            session, tenant_id=tenant_id, member_github_id=member.github_id
        )
        legacy_login = login if norm_marker_login is not None else None
        attribution_unavailable = (
            legacy_login is None and not evidence.has_trusted_member_evidence()
        )
        if attribution_unavailable:
            logger.warning(
                "member purge executed with placeholder login and no trusted raw evidence"
            )
        anonymized = _anonymize_member_activity(
            session,
            tenant_id=tenant_id,
            member_github_id=member.github_id,
            legacy_login=legacy_login,
            evidence=evidence,
        )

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

        # Persist tenant-scoped HMAC login marker(s) strictly before replacing
        # member.login with the anonymized placeholder.
        if (
            marker_key_id is not None
            and marker_fingerprint is not None
            and marker_digest is not None
        ):
            source_ids: list[uuid.UUID | None] = (
                [uuid.UUID(cid) for cid in sorted(set(stamped_ingestion_ids))]
                if stamped_ingestion_ids
                else [None]
            )
            for source_cid in source_ids:
                source_scope = INGESTION_CONSENT_SCOPE if source_cid is not None else None
                existing_marker = session.exec(
                    select(WithdrawalLoginMarker)
                    .where(
                        WithdrawalLoginMarker.tenant_id == tenant_id,
                        WithdrawalLoginMarker.member_id == member_id,
                        WithdrawalLoginMarker.source_consent_id == source_cid,
                        WithdrawalLoginMarker.key_id == marker_key_id,
                        WithdrawalLoginMarker.login_hmac == marker_digest,
                    )
                    .execution_options(populate_existing=True)
                ).first()
                if existing_marker is None:
                    session.add(
                        WithdrawalLoginMarker(
                            tenant_id=tenant_id,
                            member_id=member_id,
                            source_consent_id=source_cid,
                            source_consent_scope=source_scope,
                            key_id=marker_key_id,
                            key_fingerprint=marker_fingerprint,
                            login_hmac=marker_digest,
                        )
                    )
            session.flush()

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
            audit_payload["triggered_by_consent_id"] = str(expected_withdrawn_consent_id)
        if attribution_unavailable:
            audit_payload["attribution_evidence"] = "unavailable"
        if deferred_audits is not None:
            deferred_audits.append((tenant_id, f"member:{member_id}", audit_payload))
        else:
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
            # The member count and consent count changed.
            invalidate_dashboard_cache(tenant_id)
        else:
            session.flush()
    except Exception:
        if commit:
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
