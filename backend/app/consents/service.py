"""Per-member consent records and withdrawal semantics (ADR-013, #145).

Three scopes, each opt-in only (no default consent):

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

One row per grant; withdrawal stamps ``withdrawn_at`` so re-granting
creates a new row and history is kept.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from sqlmodel import Session, select

from app.models import Commit, Consent, Member, PullRequest, Tenant, utcnow

SCOPE_INGESTION = "ingestion"
SCOPE_CONTRIBUTION_MAP = "contribution_map"
SCOPE_AI_SIGNAL = "ai_signal"
CONSENT_SCOPES: tuple[str, ...] = (
    SCOPE_INGESTION,
    SCOPE_CONTRIBUTION_MAP,
    SCOPE_AI_SIGNAL,
)
CONSENT_VERSION = 1

SCOPE_ALIASES: dict[str, str] = {
    "a": SCOPE_INGESTION,
    "b": SCOPE_CONTRIBUTION_MAP,
    "c": SCOPE_AI_SIGNAL,
    SCOPE_INGESTION: SCOPE_INGESTION,
    SCOPE_CONTRIBUTION_MAP: SCOPE_CONTRIBUTION_MAP,
    SCOPE_AI_SIGNAL: SCOPE_AI_SIGNAL,
}
_ALIAS_BY_SCOPE = {
    SCOPE_INGESTION: "a",
    SCOPE_CONTRIBUTION_MAP: "b",
    SCOPE_AI_SIGNAL: "c",
}


def resolve_scope(scope: str) -> str:
    """Map a brief item alias (a/b/c) or canonical name to the scope."""
    key = scope.strip().lower()
    if key not in SCOPE_ALIASES:
        raise ValueError(f"unknown consent scope: {scope}")
    return SCOPE_ALIASES[key]


def alias_for(scope: str) -> str:
    return _ALIAS_BY_SCOPE[scope]


def lock_tenant_members(
    session: Session, tenant_id: uuid.UUID
) -> list[Member]:
    """Lock the tenant row and currently visible member rows in ascending id order.

    Acquires ``Tenant`` with ``FOR NO KEY UPDATE`` and then existing ``Member``
    rows for the tenant with ``FOR UPDATE`` (``populate_existing=True``).

    Guarantees and limits under PostgreSQL ``READ COMMITTED``:
    - **Cooperating callers:** serializes paths that acquire this helper first
      (``execute_member_purge``, ``run_retention``,
      ``reconcile_legacy_withdrawal``, and ``load_withdrawal_filter`` with
      ``lock_members=True`` used by webhook intake, replay, and backfill),
      including when the tenant currently has 0 ``Member`` rows, preventing
      cross-member lock inversions (e.g., ``M2.id < M1.id``) among those paths.
    - **Existing rows:** blocks concurrent updates and ``lock_member`` calls
      (``grant_consent``, ``withdraw_consent``, existing-member refresh in
      ``ensure_member``) plus FK checks referencing the locked ``Member`` rows
      until the holding transaction ends.
    - **New inserts allowed:** ``FOR NO KEY UPDATE`` on ``Tenant`` is
      compatible with FK ``FOR KEY SHARE`` checks, so this helper does **not**
      block phantom ``Member`` inserts (nor subsequent consent writes on those
      newly inserted rows).
    - **Visibility timing:** newly inserted ``Member`` rows committed after
      this statement's snapshot are absent from the returned list and unlocked
      for the remainder of the current call.
    - **Deferred obligations:** withdrawals recorded for concurrently inserted
      members are handled by their queued purge job or a subsequent retention
      sweep rather than the in-flight locked pass.
    """
    session.exec(
        select(Tenant.id)
        .where(Tenant.id == tenant_id)
        .with_for_update(key_share=True)
    ).first()
    return list(
        session.exec(
            select(Member)
            .where(Member.tenant_id == tenant_id)
            .order_by(cast(Any, Member.id).asc())
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )


def lock_member(
    session: Session, tenant_id: uuid.UUID, member_id: uuid.UUID
) -> Member | None:
    """Lock a member row within its tenant to serialize consent and purge writes."""
    return session.exec(
        select(Member)
        .where(Member.id == member_id, Member.tenant_id == tenant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()


def active_consent(
    session: Session,
    member_id: uuid.UUID,
    scope: str,
    *,
    tenant_id: uuid.UUID | None = None,
    version: int = CONSENT_VERSION,
) -> Consent | None:
    conditions = [
        Consent.member_id == member_id,
        Consent.scope_item == scope,
        Consent.consent_version == version,
        Consent.withdrawn_at == None,
    ]
    if tenant_id is not None:
        conditions.append(Consent.tenant_id == tenant_id)
    return session.exec(
        select(Consent)
        .where(*conditions)
        .execution_options(populate_existing=True)
    ).first()


class InvalidConsentStateError(RuntimeError):
    """Raised when a consent row violates the withdrawal/purge state invariant."""


def _load_ingestion_history(
    session: Session,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    *,
    version: int = CONSENT_VERSION,
) -> list[Consent]:
    """Load ingestion consent history fresh from DB and reject invalid states."""
    rows = list(
        session.exec(
            select(Consent)
            .where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == member_id,
                Consent.scope_item == SCOPE_INGESTION,
                Consent.consent_version == version,
            )
            .execution_options(populate_existing=True)
        ).all()
    )
    for row in rows:
        if row.withdrawn_at is None and row.purged_at is not None:
            raise InvalidConsentStateError(
                "invalid consent state: purged_at set without withdrawn_at"
            )
        if row.legacy_unreconciled and (
            row.withdrawn_at is None or row.purged_at is not None
        ):
            raise InvalidConsentStateError(
                "invalid consent state: legacy_unreconciled requires "
                "withdrawn_at IS NOT NULL and purged_at IS NULL"
            )
    return rows


def ingestion_authorization_state(
    session: Session,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    *,
    version: int = CONSENT_VERSION,
) -> str:
    """Return current ingestion consent authorization state for a member.

    - ``"active"``: an active grant exists (``withdrawn_at IS NULL``).
    - ``"withdrawn"``: no active grant exists and at least one withdrawal row
      exists (whether pending purge, purged, or unresolved legacy).
    - ``"none"``: no ingestion consent history exists.
    """
    rows = _load_ingestion_history(session, tenant_id, member_id, version=version)
    if any(row.withdrawn_at is None for row in rows):
        return "active"
    if any(row.withdrawn_at is not None for row in rows):
        return "withdrawn"
    return "none"


def ingestion_purge_eligibility(
    session: Session,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    *,
    expected_withdrawn_consent_id: uuid.UUID | None = None,
    allow_multiple_pending: bool = False,
    member_active: bool | None = None,
    skip_ambiguous_legacy: bool = True,
    version: int = CONSENT_VERSION,
) -> str:
    """Evaluate whether an ingestion withdrawal purge may execute.

    Uses durable per-row ``legacy_unreconciled`` classification (never sibling
    ``purged_at`` or ``Member.active`` heuristics). Returns:
    - ``"regranted"``: an active ingestion grant exists (never purge/stamp).
    - ``"withdrawn"``: eligible ordinary pending withdrawal obligation exists.
    - ``"already_purged"``: target (or all) withdrawn row(s) already completed.
    - ``"ambiguous_legacy"``: target (or legacy 2-arg match) is an unresolved
      pre-migration withdrawal row.
    - ``"ambiguous"``: multiple ordinary pending rows without a target id.
    - ``"stale"``: no matching withdrawn ingestion row exists.
    """
    del member_active  # retained in signature for caller compatibility
    rows = _load_ingestion_history(session, tenant_id, member_id, version=version)
    if any(row.withdrawn_at is None for row in rows):
        return "regranted"
    withdrawn = [row for row in rows if row.withdrawn_at is not None]
    if not withdrawn:
        return "stale"
    purged = [row for row in withdrawn if row.purged_at is not None]
    legacy_pending = [
        row for row in withdrawn if row.purged_at is None and row.legacy_unreconciled
    ]
    ordinary_pending = [
        row
        for row in withdrawn
        if row.purged_at is None and not row.legacy_unreconciled
    ]
    if expected_withdrawn_consent_id is not None:
        if any(row.id == expected_withdrawn_consent_id for row in purged):
            return "already_purged"
        if any(row.id == expected_withdrawn_consent_id for row in legacy_pending):
            return "ambiguous_legacy" if skip_ambiguous_legacy else "withdrawn"
        if any(row.id == expected_withdrawn_consent_id for row in ordinary_pending):
            return "withdrawn"
        return "stale"
    if allow_multiple_pending:
        if ordinary_pending:
            return "withdrawn"
        if legacy_pending:
            return "ambiguous_legacy"
        return "already_purged"
    if legacy_pending and skip_ambiguous_legacy:
        return "ambiguous_legacy"
    if len(ordinary_pending) > 1:
        return "ambiguous"
    if ordinary_pending:
        return "withdrawn"
    return "already_purged"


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
        .order_by(Consent.granted_at, Consent.id)  # type: ignore[arg-type]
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
    lock_member(session, tenant_id, member_id)
    existing = active_consent(session, member_id, canonical, tenant_id=tenant_id)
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
    lock_member(session, tenant_id, member_id)
    existing = active_consent(session, member_id, canonical, tenant_id=tenant_id)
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
