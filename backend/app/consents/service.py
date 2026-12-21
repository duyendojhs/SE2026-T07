"""Per-member consent records and withdrawal semantics (ADR-013, #145).

Four scopes, each opt-in only (no default consent):

- ``ingestion`` (brief item a): personal metadata processing. Withdrawal
  schedules deletion/anonymization within 24h (worker job + retention
  sweep backstop).
- ``contribution_map`` (brief item b): showing raw personal activity
  counts on the contribution map. Withdrawal hides the row immediately
  because every reader filters on active consent.
- ``ai_signal`` (brief item c): workspace-wide AI annotation flag. The
  flag is on only when every active member holds an active grant.
  Withdrawal turns the flag off, clears stored self-declared signals for
  the tenant and rule re-evaluation follows with annotations removed.
- ``pulse`` (brief item d, separate weekly Pulse consent): submitting the
  pseudonymous weekly pulse survey. Withdrawal deletes that member's pulse
  rows inline by recomputing respondent keys; aggregates recompute and may
  drop below the reporting floor. Re-granting does not backfill answers.

One row per grant; withdrawal stamps ``withdrawn_at`` so re-granting
creates a new row and history is kept.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlmodel import Session, select

from app.models import Commit, Consent, Member, PullRequest, utcnow

SCOPE_INGESTION = "ingestion"
SCOPE_CONTRIBUTION_MAP = "contribution_map"
SCOPE_AI_SIGNAL = "ai_signal"
SCOPE_PULSE = "pulse"
CONSENT_SCOPES: tuple[str, ...] = (
    SCOPE_INGESTION,
    SCOPE_CONTRIBUTION_MAP,
    SCOPE_AI_SIGNAL,
    SCOPE_PULSE,
)
CONSENT_VERSION = 1

SCOPE_ALIASES: dict[str, str] = {
    "a": SCOPE_INGESTION,
    "b": SCOPE_CONTRIBUTION_MAP,
    "c": SCOPE_AI_SIGNAL,
    "d": SCOPE_PULSE,
    SCOPE_INGESTION: SCOPE_INGESTION,
    SCOPE_CONTRIBUTION_MAP: SCOPE_CONTRIBUTION_MAP,
    SCOPE_AI_SIGNAL: SCOPE_AI_SIGNAL,
    SCOPE_PULSE: SCOPE_PULSE,
}
_ALIAS_BY_SCOPE = {
    SCOPE_INGESTION: "a",
    SCOPE_CONTRIBUTION_MAP: "b",
    SCOPE_AI_SIGNAL: "c",
    SCOPE_PULSE: "d",
}


def resolve_scope(scope: str) -> str:
    """Map a brief item alias (a/b/c/d) or canonical name to the scope."""
    key = scope.strip().lower()
    if key not in SCOPE_ALIASES:
        raise ValueError(f"unknown consent scope: {scope}")
    return SCOPE_ALIASES[key]


def alias_for(scope: str) -> str:
    return _ALIAS_BY_SCOPE[scope]


def active_consent(
    session: Session,
    member_id: uuid.UUID,
    scope: str,
    *,
    version: int = CONSENT_VERSION,
) -> Consent | None:
    return session.exec(
        select(Consent).where(
            Consent.member_id == member_id,
            Consent.scope_item == scope,
            Consent.consent_version == version,
            Consent.withdrawn_at == None,
        )
    ).first()


def has_active_consent(
    session: Session,
    member_id: uuid.UUID,
    scope: str,
    *,
    version: int = CONSENT_VERSION,
) -> bool:
    return active_consent(session, member_id, scope, version=version) is not None


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def consent_state(session: Session, member: Member, scope: str) -> dict[str, Any]:
    """Current state of one scope for one member from stored history."""
    rows = session.exec(
        select(Consent)
        .where(
            Consent.tenant_id == member.tenant_id,
            Consent.member_id == member.id,
            Consent.scope_item == scope,
        )
        .order_by(Consent.granted_at)  # type: ignore[arg-type]
    ).all()
    active = next(
        (
            row
            for row in rows
            if row.consent_version == CONSENT_VERSION and row.withdrawn_at is None
        ),
        None,
    )
    latest = rows[-1] if rows else None
    return {
        "scope": scope,
        "alias": alias_for(scope),
        "version": CONSENT_VERSION,
        "granted": active is not None,
        "granted_at": _iso(active.granted_at) if active is not None else None,
        "withdrawn_at": (
            _iso(latest.withdrawn_at)
            if active is None and latest is not None
            else None
        ),
    }


def member_consents(session: Session, member: Member) -> dict[str, Any]:
    return {
        "version": CONSENT_VERSION,
        "scopes": [consent_state(session, member, scope) for scope in CONSENT_SCOPES],
    }


def grant_consent(
    session: Session,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    scope: str,
) -> tuple[Consent, bool]:
    """Explicit opt-in. Idempotent: an active grant is returned as-is."""
    canonical = resolve_scope(scope)
    existing = active_consent(session, member_id, canonical)
    if existing is not None:
        return existing, False
    consent = Consent(
        tenant_id=tenant_id,
        member_id=member_id,
        scope_item=canonical,
        consent_version=CONSENT_VERSION,
        granted_at=utcnow(),
        withdrawn_at=None,
    )
    session.add(consent)
    session.flush()
    return consent, True


def withdraw_consent(
    session: Session,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    scope: str,
) -> tuple[Consent | None, bool]:
    """Stamp the active grant withdrawn. Returns (row, changed)."""
    canonical = resolve_scope(scope)
    existing = active_consent(session, member_id, canonical)
    if existing is None:
        return None, False
    existing.withdrawn_at = utcnow()
    session.add(existing)
    session.flush()
    return existing, True


def clear_tenant_ai_signals(session: Session, tenant_id: uuid.UUID) -> dict[str, int]:
    """Clear stored self-declared AI signals for a tenant (scope c exit)."""
    prs = session.exec(
        select(PullRequest).where(PullRequest.tenant_id == tenant_id)
    ).all()
    prs_cleared = 0
    for pr in prs:
        if pr.ai_signal or pr.ai_signal_reason is not None:
            prs_cleared += 1
        pr.ai_signal = False
        pr.ai_signal_reason = None
        session.add(pr)
    commits = session.exec(select(Commit).where(Commit.tenant_id == tenant_id)).all()
    commits_cleared = 0
    for commit in commits:
        if commit.ai_coauthored:
            commits_cleared += 1
        commit.ai_coauthored = False
        session.add(commit)
    session.flush()
    return {"prs_cleared": prs_cleared, "commits_cleared": commits_cleared}
