"""Tenant-scoped HMAC key ring validation for withdrawal login markers (#177).

Covers configuration parsing, normalization, domain-separated HMAC-SHA256
digest/fingerprint computation, and zero-PII/zero-secret preflight integrity
checks. Does not implement ingestion actor filtering or raw payload redaction.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import text
from sqlmodel import Session, select

from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_INGESTION,
    ingestion_authorization_state,
    lock_members_in_order,
    lock_tenants,
)
from app.core.config import settings
from app.models import Consent, Member, WithdrawalLoginMarker

_WITHDRAWN_LOGIN_PREFIX = "withdrawn-"
_KEY_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
_MIN_MARKER_SECRET_LEN = 16
# Two-argument PostgreSQL advisory lock namespace (objsubid=2) stays completely
# disjoint from AuditService's one-argument per-tenant locks (objsubid=1).
_MARKER_KEY_LOCK_CLASSID = int.from_bytes(
    hashlib.sha256(b"withdrawal-marker-key-registry:v1").digest()[:4],
    "big",
    signed=True,
)
_MARKER_KEY_LOCK_OBJID = 0
logger = logging.getLogger(__name__)


class WithdrawalMarkerKeyError(RuntimeError):
    """Raised when withdrawal marker HMAC keys are missing, invalid, or mismatched."""


def is_withdrawn_placeholder_login(login: str | None) -> bool:
    """Return True when ``login`` is the anonymized post-purge placeholder."""
    if not login:
        return False
    normalized = login.strip().lower()
    if not normalized.startswith(_WITHDRAWN_LOGIN_PREFIX):
        return False
    suffix = normalized[len(_WITHDRAWN_LOGIN_PREFIX) :]
    return len(suffix) == 12 and all(ch in "0123456789abcdef" for ch in suffix)


def normalize_login_for_marker(login: str | None) -> str | None:
    """Normalize a GitHub login for HMAC marker storage and comparison."""
    if not login:
        return None
    cleaned = login.strip().lower()
    if not cleaned or is_withdrawn_placeholder_login(cleaned):
        return None
    return cleaned


def _lp(part: bytes) -> bytes:
    return len(part).to_bytes(4, "big") + part


def compute_login_marker_hmac(key_bytes: bytes, tenant_id: uuid.UUID, normalized_login: str) -> str:
    """Length-prefixed tenant-scoped HMAC-SHA256 hex digest (64 lowercase chars)."""
    message = (
        _lp(b"withdrawal-login-marker:v1")
        + _lp(str(tenant_id).encode("ascii"))
        + _lp(normalized_login.encode("utf-8"))
    )
    return hmac.new(key_bytes, message, hashlib.sha256).hexdigest()


def compute_marker_key_fingerprint(key_bytes: bytes) -> str:
    """Non-secret domain-separated HMAC-SHA256 fingerprint for a marker key."""
    return hmac.new(key_bytes, b"withdrawal-marker-key-fp:v1", hashlib.sha256).hexdigest()


def _parse_json_object_pairs(raw_prev: str) -> tuple[list[tuple[Any, Any]] | None, bool]:
    """Parse JSON keeping root object key/value pairs so duplicate keys are detected."""
    stack: list[list[tuple[str, Any]]] = []

    def _hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        stack.append(pairs)
        return dict(pairs)

    try:
        parsed = json.loads(raw_prev, object_pairs_hook=_hook)
    except (json.JSONDecodeError, ValueError):
        return None, False
    if not isinstance(parsed, dict):
        return None, True
    return stack[-1], True


def _parse_marker_key_ring() -> tuple[dict[str, bytes], dict[str, str], list[str]]:
    """Parse active and previous marker HMAC keys strictly without leaking secrets.

    Returns ``(ring, fingerprints, errors)`` where ``errors`` contains only
    non-secret diagnostic codes (never key material or raw JSON).
    """
    ring: dict[str, bytes] = {}
    fingerprints: dict[str, str] = {}
    errors: list[str] = []

    current_secret = settings.withdrawal_marker_hmac_secret
    current_key_id = settings.withdrawal_marker_key_id
    if current_secret is not None:
        if current_secret == "":
            errors.append("current_secret_empty")
        elif current_secret != current_secret.strip():
            errors.append("current_secret_whitespace")
        elif not _KEY_ID_RE.fullmatch(current_key_id):
            errors.append("current_key_id_invalid")
        else:
            try:
                secret_bytes = current_secret.encode("utf-8")
            except UnicodeEncodeError:
                errors.append("current_secret_invalid_encoding")
            else:
                if len(secret_bytes) < _MIN_MARKER_SECRET_LEN:
                    errors.append("current_secret_too_short")
                elif current_secret in {
                    settings.audit_hmac_secret,
                    settings.session_secret,
                }:
                    errors.append("current_secret_reuses_shared_secret")
                else:
                    ring[current_key_id] = secret_bytes
                    fingerprints[current_key_id] = compute_marker_key_fingerprint(secret_bytes)

    raw_prev = settings.withdrawal_marker_previous_secrets
    if raw_prev is not None and raw_prev != "":
        pairs, valid_json = _parse_json_object_pairs(raw_prev)
        if not valid_json:
            errors.append("previous_secrets_invalid_json")
        elif pairs is None:
            errors.append("previous_secrets_not_object")
        else:
            seen_prev_ids: set[str] = set()
            for key_id, secret_val in pairs:
                if not isinstance(key_id, str) or not _KEY_ID_RE.fullmatch(key_id):
                    errors.append("previous_key_id_invalid")
                    continue
                if key_id in ring or key_id in seen_prev_ids:
                    errors.append("duplicate_key_id")
                    # Invalidate any shadowed key_id so readers fail closed
                    # rather than trusting the wrong secret bytes.
                    ring.pop(key_id, None)
                    fingerprints.pop(key_id, None)
                    continue
                seen_prev_ids.add(key_id)
                if not isinstance(secret_val, str):
                    errors.append("previous_secret_invalid_type")
                    continue
                if secret_val != secret_val.strip():
                    errors.append("previous_secret_whitespace")
                    continue
                try:
                    secret_bytes = secret_val.encode("utf-8")
                except UnicodeEncodeError:
                    errors.append("previous_secret_invalid_encoding")
                    continue
                if len(secret_bytes) < _MIN_MARKER_SECRET_LEN:
                    errors.append("previous_secret_too_short")
                    continue
                if secret_val in {
                    settings.audit_hmac_secret,
                    settings.session_secret,
                }:
                    errors.append("previous_secret_reuses_shared_secret")
                    continue
                ring[key_id] = secret_bytes
                fingerprints[key_id] = compute_marker_key_fingerprint(secret_bytes)
    return ring, fingerprints, errors


def load_withdrawal_marker_key_ring() -> dict[str, bytes]:
    """Load valid active and retained previous HMAC keys without leaking secrets."""
    ring, _fps, errors = _parse_marker_key_ring()
    if errors:
        logger.error(
            "withdrawal marker key ring validation failed (error_count=%d, codes=%s)",
            len(errors),
            ",".join(sorted(set(errors))),
        )
    return ring


def active_withdrawal_marker_key() -> tuple[str, bytes]:
    """Return the active (key_id, key_bytes) pair or raise fail-closed."""
    secret = settings.withdrawal_marker_hmac_secret
    key_id = settings.withdrawal_marker_key_id
    if secret is None or not secret:
        raise WithdrawalMarkerKeyError("withdrawal_marker_hmac_secret is not configured")
    if secret != secret.strip():
        raise WithdrawalMarkerKeyError(
            "withdrawal_marker_hmac_secret must not have leading or trailing whitespace"
        )
    try:
        secret_bytes = secret.encode("utf-8")
    except UnicodeEncodeError:
        raise WithdrawalMarkerKeyError(
            "withdrawal_marker_hmac_secret contains invalid encoding"
        ) from None
    if len(secret_bytes) < _MIN_MARKER_SECRET_LEN:
        raise WithdrawalMarkerKeyError(
            "withdrawal_marker_hmac_secret is shorter than minimum length"
        )
    if not _KEY_ID_RE.fullmatch(key_id):
        raise WithdrawalMarkerKeyError("withdrawal_marker_key_id is invalid")
    ring, _fps, errors = _parse_marker_key_ring()
    if errors or key_id not in ring:
        raise WithdrawalMarkerKeyError("withdrawal marker key ring configuration is invalid")
    return key_id, secret_bytes


def acquire_marker_key_write_lock(session: Session) -> None:
    """Serialize withdrawal marker key registration across tenants on PostgreSQL.

    Must be acquired strictly AFTER tenant and member row locks and strictly
    BEFORE reading/writing ``withdrawal_login_markers`` or acquiring per-tenant
    audit advisory locks. Released automatically on commit or rollback.
    """
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return
    session.execute(
        text("SELECT pg_advisory_xact_lock(:classid, :objid)"),
        {
            "classid": _MARKER_KEY_LOCK_CLASSID,
            "objid": _MARKER_KEY_LOCK_OBJID,
        },
    )


def verify_marker_key_fingerprint_compatibility(
    session: Session,
    *,
    key_id: str,
    key_fingerprint: str,
    acquire_lock: bool = False,
) -> None:
    """Reject reusing ``key_id`` if any stored row (active or retired) differs.

    When ``acquire_lock=True``, takes the transaction-scoped marker registry
    advisory lock first so concurrent first-writes across tenants serialize
    under PostgreSQL ``READ COMMITTED`` and cannot split a single ``key_id``
    across incompatible fingerprints.
    """
    if acquire_lock:
        acquire_marker_key_write_lock(session)
    rows = session.exec(
        select(WithdrawalLoginMarker.key_fingerprint)
        .where(WithdrawalLoginMarker.key_id == key_id)
        .distinct()
        .execution_options(populate_existing=True)
    ).all()
    for stored_fp in rows:
        if stored_fp is None or not hmac.compare_digest(stored_fp, key_fingerprint):
            logger.error("withdrawal marker key_fingerprint mismatch for configured key_id")
            raise WithdrawalMarkerKeyError(
                "withdrawal marker key_fingerprint mismatch for configured key_id"
            )


def check_withdrawal_marker_key_integrity(
    session: Session, *, require_active_key: bool = False
) -> dict[str, Any]:
    """Zero-PII, zero-secret preflight check for marker key ring and stored rows."""
    ring, fps, errors = _parse_marker_key_ring()
    active_key_id = settings.withdrawal_marker_key_id
    active_key_configured = (
        settings.withdrawal_marker_hmac_secret is not None
        and active_key_id in ring
        and active_key_id in fps
        and not errors
    )
    active_key_fp = fps[active_key_id] if active_key_configured else None
    safe_active_key_id = active_key_id if active_key_configured else None

    missing_key_ids: set[str] = set()
    mismatched_key_ids: set[str] = set()
    active_rows = session.exec(
        select(WithdrawalLoginMarker.key_id, WithdrawalLoginMarker.key_fingerprint)
        .where(WithdrawalLoginMarker.retired_at == None)
        .distinct()
    ).all()
    for row_key_id, row_fp in active_rows:
        if row_key_id not in ring or row_key_id not in fps:
            missing_key_ids.add(row_key_id)
            continue
        if row_fp is None or not hmac.compare_digest(fps[row_key_id], row_fp):
            mismatched_key_ids.add(row_key_id)

    retired_rows = session.exec(
        select(WithdrawalLoginMarker.key_id, WithdrawalLoginMarker.key_fingerprint)
        .where(WithdrawalLoginMarker.retired_at != None)
        .distinct()
    ).all()
    for row_key_id, row_fp in retired_rows:
        if (
            row_key_id in ring
            and row_key_id in fps
            and (row_fp is None or not hmac.compare_digest(fps[row_key_id], row_fp))
        ):
            mismatched_key_ids.add(row_key_id)

    blocking = bool(
        errors
        or missing_key_ids
        or mismatched_key_ids
        or (require_active_key and not active_key_configured)
    )
    return {
        "status": "blocked" if blocking else "pass",
        "active_key_configured": active_key_configured,
        "active_key_id": safe_active_key_id,
        "active_key_fingerprint": active_key_fp,
        "key_ring_error_count": len(errors),
        "key_ring_errors": sorted(set(errors)),
        "missing_key_ids": sorted(missing_key_ids),
        "mismatched_key_ids": sorted(mismatched_key_ids),
        "active_distinct_keys": len(active_rows),
        "retired_distinct_keys": len(retired_rows),
    }


def verify_runtime_marker_key_readiness(session: Session) -> dict[str, Any]:
    """Fail-closed startup check shared by backend preflight and ARQ worker.

    Requires a valid dedicated active key (even when the table is empty) and
    validates every active/retired marker row against the loaded key ring.
    Raises ``WithdrawalMarkerKeyError`` with static diagnostic codes only.
    """
    report = check_withdrawal_marker_key_integrity(session, require_active_key=True)
    if report["status"] != "pass":
        reasons: list[str] = list(report["key_ring_errors"])
        if not report["active_key_configured"] and not reasons:
            reasons.append("active_key_missing")
        if report["missing_key_ids"]:
            reasons.append("missing_active_marker_keys")
        if report["mismatched_key_ids"]:
            reasons.append("mismatched_marker_key_fingerprints")
        logger.error(
            "withdrawal marker key readiness failed (codes=%s)",
            ",".join(sorted(set(reasons))),
        )
        raise WithdrawalMarkerKeyError(
            "withdrawal marker key readiness failed: " + ",".join(sorted(set(reasons)))
        )
    logger.info(
        "withdrawal marker key readiness passed (key_id=%s, fingerprint=%s, active_keys=%d, retired_keys=%d)",
        report["active_key_id"],
        report["active_key_fingerprint"],
        report["active_distinct_keys"],
        report["retired_distinct_keys"],
    )
    return report


def is_bot_or_org_actor(actor: Any) -> bool:
    """Return True for bot or organization accounts (out of scope for personal consent)."""
    if not isinstance(actor, dict):
        return False
    actor_type = str(actor.get("type") or "").casefold()
    if actor_type in ("bot", "organization"):
        return True
    login = actor.get("login")
    return isinstance(login, str) and login.strip().lower().endswith("[bot]")


def extract_github_user_id(user: Any) -> int | None:
    """Return a trustworthy positive integer GitHub user ID, or None."""
    if not isinstance(user, dict):
        return None
    raw_id = user.get("id")
    if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
        return None
    return raw_id


def withdrawn_github_ids(
    session: Session,
    tenant_id: uuid.UUID,
    github_ids: set[int],
) -> set[int]:
    """Lock tenant and matching members in order and return unconsented IDs.

    Returns every ID in ``github_ids`` that does not belong to a tenant member
    holding an active ``ingestion`` consent grant (``withdrawn``, ``none``, or
    non-member). Must only be called outside network I/O. Preserves the global
    lock order: ``Tenant (FOR NO KEY UPDATE) -> Member (FOR UPDATE, ascending id)``.
    """
    if not github_ids:
        return set()
    lock_tenants(session, [tenant_id])
    matched = list(
        session.exec(
            select(Member.id, Member.github_id).where(
                Member.tenant_id == tenant_id,
                cast(Any, Member.github_id).in_(sorted(github_ids)),
            )
        ).all()
    )
    if not matched:
        return set(github_ids)
    locked_members = lock_members_in_order(
        session, [(tenant_id, member_id) for member_id, _gh_id in matched]
    )
    allowed: set[int] = set()
    for member in locked_members:
        if ingestion_authorization_state(session, tenant_id, member.id) == "active":
            allowed.add(member.github_id)
    return set(github_ids) - allowed


def _strip_nested_git_identity(commit: dict[str, Any], role: str) -> dict[str, Any]:
    nested = commit.get(role)
    if not isinstance(nested, dict):
        return commit
    commit_copy = dict(commit)
    commit_copy[role] = {
        key: value for key, value in nested.items() if key not in ("name", "email")
    }
    return commit_copy


def commit_blocked_roles(payload: dict[str, Any], blocked_github_ids: set[int]) -> set[str]:
    """Return commit actor roles (``author``/``committer``) matching blocked IDs."""
    if not blocked_github_ids:
        return set()
    blocked: set[str] = set()
    for role in ("author", "committer"):
        gh_id = extract_github_user_id(payload.get(role))
        if gh_id is not None and gh_id in blocked_github_ids:
            blocked.add(role)
    return blocked


def redact_commit_roles(payload: dict[str, Any], roles: set[str]) -> dict[str, Any]:
    """Return a copy of a commit payload with the named actor roles redacted.

    Preserves timestamps (``date``), ``commit.message`` (for transient
    AI-trailer/subject derivation), and any role not in ``roles``.
    """
    redact_author = "author" in roles
    redact_committer = "committer" in roles
    if not redact_author and not redact_committer:
        return payload
    redacted = dict(payload)
    commit = payload.get("commit")
    commit_copy = dict(commit) if isinstance(commit, dict) else None
    if redact_author:
        redacted["author"] = None
        if commit_copy is not None:
            commit_copy = _strip_nested_git_identity(commit_copy, "author")
    if redact_committer:
        redacted["committer"] = None
        if commit_copy is not None:
            commit_copy = _strip_nested_git_identity(commit_copy, "committer")
    if commit_copy is not None:
        redacted["commit"] = commit_copy
    return redacted


def redact_commit_actors(payload: dict[str, Any], blocked_github_ids: set[int]) -> dict[str, Any]:
    """Return a copy of a commit payload with withdrawn author/committer removed.

    Evaluates ``author`` and ``committer`` independently using trusted positive
    integer GitHub IDs. Preserves timestamps (``date``), ``commit.message``
    (for transient AI-trailer/subject derivation), and unrelated actors.
    """
    return redact_commit_roles(payload, commit_blocked_roles(payload, blocked_github_ids))


def redact_commit_author(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a commit payload with author identity fields removed."""
    redacted = dict(payload)
    redacted["author"] = None
    commit = payload.get("commit")
    if isinstance(commit, dict):
        redacted["commit"] = _strip_nested_git_identity(commit, "author")
    return redacted


@dataclass(frozen=True)
class WithdrawalActorFilter:
    """Tenant-scoped snapshot of ingestion-consent authorization for filtering.

    Requires an active ``ingestion`` consent grant (ADR-013 Option A) to retain
    a human actor's GitHub login. Bots and organizations are out of scope and
    never redacted. Valid positive integer GitHub IDs take precedence over login
    strings. Missing-ID login fallback checks withdrawn markers/pending logins
    first and allows only active-consent member logins (or active re-grant
    markers when ``member.login`` is still an anonymized placeholder), never
    ``display_name``.
    """

    tenant_id: uuid.UUID
    blocked_github_ids: frozenset[int]
    blocked_login_hmacs: frozenset[tuple[str, str]]
    key_ring: dict[str, bytes]
    pending_normalized_logins: frozenset[str]
    allowed_github_ids: frozenset[int] = frozenset()
    allowed_normalized_logins: frozenset[str] = frozenset()
    allowed_login_hmacs: frozenset[tuple[str, str]] = frozenset()

    def _matches_hmac_set(self, norm_login: str, hmac_set: frozenset[tuple[str, str]]) -> bool:
        if not hmac_set:
            return False
        active_key_ids = {key_id for key_id, _digest in hmac_set}
        computed_by_key: dict[str, str] = {}
        for key_id in active_key_ids:
            key_bytes = self.key_ring.get(key_id)
            if key_bytes is not None:
                computed_by_key[key_id] = compute_login_marker_hmac(
                    key_bytes, self.tenant_id, norm_login
                )
        for key_id, stored_digest in hmac_set:
            candidate = computed_by_key.get(key_id)
            if candidate is not None and hmac.compare_digest(candidate, stored_digest):
                return True
        return False

    def is_actor_withdrawn(self, actor: Any) -> bool:
        """Return True if ``actor`` lacks active ingestion consent and must be redacted."""
        if not isinstance(actor, dict) or is_bot_or_org_actor(actor):
            return False
        gh_id = extract_github_user_id(actor)
        if gh_id is not None:
            return gh_id not in self.allowed_github_ids
        norm_login = normalize_login_for_marker(actor.get("login"))
        if norm_login is None:
            return False
        if norm_login in self.pending_normalized_logins:
            return True
        if self._matches_hmac_set(norm_login, self.blocked_login_hmacs):
            return True
        if norm_login in self.allowed_normalized_logins:
            return False
        return not self._matches_hmac_set(norm_login, self.allowed_login_hmacs)


def load_withdrawal_actor_filter(
    session: Session,
    tenant_id: uuid.UUID,
    github_ids: set[int],
    *,
    include_login_fallback: bool = False,
) -> WithdrawalActorFilter:
    """Lock tenant and relevant members in order and return a fresh actor filter.

    Must only be called outside network I/O. Preserves global lock order:
    ``Tenant (FOR NO KEY UPDATE) -> Member (FOR UPDATE, ascending id)``.
    Fails closed with ``WithdrawalMarkerKeyError`` when active markers belonging
    to a currently withdrawn member exist and the required HMAC key is missing,
    invalid, or mismatched.
    """
    empty = WithdrawalActorFilter(
        tenant_id=tenant_id,
        blocked_github_ids=frozenset(),
        blocked_login_hmacs=frozenset(),
        key_ring={},
        pending_normalized_logins=frozenset(),
    )
    if not github_ids and not include_login_fallback:
        return empty

    lock_tenants(session, [tenant_id])
    member_ids: set[uuid.UUID] = set()
    if github_ids:
        member_ids.update(
            session.exec(
                select(Member.id).where(
                    Member.tenant_id == tenant_id,
                    cast(Any, Member.github_id).in_(sorted(github_ids)),
                )
            ).all()
        )
    active_markers: list[WithdrawalLoginMarker] = []
    if include_login_fallback:
        active_markers = list(
            session.exec(
                select(WithdrawalLoginMarker)
                .where(
                    WithdrawalLoginMarker.tenant_id == tenant_id,
                    WithdrawalLoginMarker.retired_at == None,
                )
                .execution_options(populate_existing=True)
            ).all()
        )
        member_ids.update(row.member_id for row in active_markers)
        pending_ids = session.exec(
            select(Consent.member_id)
            .where(
                Consent.tenant_id == tenant_id,
                Consent.scope_item == SCOPE_INGESTION,
                Consent.withdrawn_at != None,
                Consent.purged_at == None,
            )
            .distinct()
        ).all()
        member_ids.update(pending_ids)
        active_consent_ids = session.exec(
            select(Consent.member_id)
            .where(
                Consent.tenant_id == tenant_id,
                Consent.scope_item == SCOPE_INGESTION,
                Consent.consent_version == CONSENT_VERSION,
                Consent.withdrawn_at == None,
            )
            .distinct()
        ).all()
        member_ids.update(active_consent_ids)

    if not member_ids:
        return WithdrawalActorFilter(
            tenant_id=tenant_id,
            blocked_github_ids=frozenset(github_ids),
            blocked_login_hmacs=frozenset(),
            key_ring={},
            pending_normalized_logins=frozenset(),
        )

    locked_members = lock_members_in_order(
        session, [(tenant_id, member_id) for member_id in member_ids]
    )
    states = {
        member.id: ingestion_authorization_state(session, tenant_id, member.id)
        for member in locked_members
    }
    allowed_gh_ids = frozenset(
        member.github_id
        for member in locked_members
        if member.github_id in github_ids and states[member.id] == "active"
    )
    blocked_gh_ids = frozenset(gh_id for gh_id in github_ids if gh_id not in allowed_gh_ids)
    pending_logins: set[str] = set()
    allowed_logins: set[str] = set()
    blocked_hmacs: set[tuple[str, str]] = set()
    allowed_hmacs: set[tuple[str, str]] = set()
    ring: dict[str, bytes] = {}
    if include_login_fallback:
        for member in locked_members:
            state = states[member.id]
            norm = normalize_login_for_marker(member.login)
            if norm is None:
                continue
            if state == "withdrawn":
                pending_logins.add(norm)
            elif state == "active":
                allowed_logins.add(norm)
        withdrawn_markers = [
            row for row in active_markers if states.get(row.member_id) == "withdrawn"
        ]
        regranted_markers = [row for row in active_markers if states.get(row.member_id) == "active"]
        if withdrawn_markers or regranted_markers:
            parsed_ring, fps, errors = _parse_marker_key_ring()
            if withdrawn_markers:
                if errors:
                    raise WithdrawalMarkerKeyError(
                        "withdrawal marker key ring configuration is invalid"
                    )
                for row in withdrawn_markers:
                    if (
                        row.key_id not in parsed_ring
                        or row.key_id not in fps
                        or row.key_fingerprint is None
                        or not hmac.compare_digest(fps[row.key_id], row.key_fingerprint)
                    ):
                        raise WithdrawalMarkerKeyError(
                            "withdrawal marker key unavailable or mismatched for active marker"
                        )
                    blocked_hmacs.add((row.key_id, row.login_hmac))
                ring = parsed_ring
            if regranted_markers and not errors:
                for row in regranted_markers:
                    if (
                        row.key_id in parsed_ring
                        and row.key_id in fps
                        and row.key_fingerprint is not None
                        and hmac.compare_digest(fps[row.key_id], row.key_fingerprint)
                    ):
                        allowed_hmacs.add((row.key_id, row.login_hmac))
                        ring = parsed_ring

    return WithdrawalActorFilter(
        tenant_id=tenant_id,
        blocked_github_ids=blocked_gh_ids,
        blocked_login_hmacs=frozenset(blocked_hmacs),
        key_ring=ring,
        pending_normalized_logins=frozenset(pending_logins),
        allowed_github_ids=allowed_gh_ids,
        allowed_normalized_logins=frozenset(allowed_logins),
        allowed_login_hmacs=frozenset(allowed_hmacs),
    )


def redact_issue_actors(
    payload: dict[str, Any], actor_filter: WithdrawalActorFilter
) -> tuple[dict[str, Any], set[str]]:
    """Return a copy of an issue payload with withdrawn actors redacted.

    Covers ``user`` (author), ``closed_by`` (closer), legacy singular
    ``assignee``, individual entries in ``assignees``, and nested
    ``milestone.creator``. Returns ``(safe_payload, redacted_fields)`` so
    callers can distinguish intentional redaction from omitted fields.
    """
    redacted_fields: set[str] = set()
    out = payload
    for field_name in ("user", "closed_by", "assignee"):
        actor = payload.get(field_name)
        if actor is not None and actor_filter.is_actor_withdrawn(actor):
            if out is payload:
                out = dict(payload)
            out[field_name] = None
            redacted_fields.add(field_name)
    assignees = payload.get("assignees")
    if isinstance(assignees, list):
        kept: list[Any] = []
        changed = False
        for entry in assignees:
            if actor_filter.is_actor_withdrawn(entry):
                changed = True
                continue
            kept.append(entry)
        if changed:
            if out is payload:
                out = dict(payload)
            out["assignees"] = kept
            redacted_fields.add("assignees")
    milestone = payload.get("milestone")
    if isinstance(milestone, dict):
        creator = milestone.get("creator")
        if creator is not None and actor_filter.is_actor_withdrawn(creator):
            if out is payload:
                out = dict(payload)
            milestone_copy = dict(milestone)
            milestone_copy["creator"] = None
            out["milestone"] = milestone_copy
            redacted_fields.add("milestone.creator")
    return out, redacted_fields


def _redact_actor_list(
    items: Any, actor_filter: WithdrawalActorFilter
) -> tuple[list[Any] | None, bool]:
    if not isinstance(items, list):
        return None, False
    kept: list[Any] = []
    changed = False
    for entry in items:
        if actor_filter.is_actor_withdrawn(entry):
            changed = True
            continue
        kept.append(entry)
    return (kept, True) if changed else (None, False)


def _redact_nested_actor(
    container: Any, key: str, actor_filter: WithdrawalActorFilter
) -> dict[str, Any] | None:
    if not isinstance(container, dict):
        return None
    actor = container.get(key)
    if actor is not None and actor_filter.is_actor_withdrawn(actor):
        copied = dict(container)
        copied[key] = None
        return copied
    return None


def redact_pull_request_actors(
    payload: dict[str, Any], actor_filter: WithdrawalActorFilter
) -> dict[str, Any]:
    """Return a copy of a pull request payload with withdrawn actors redacted.

    Covers ``user``, ``merged_by``, ``closed_by``, ``assignee``, entries in
    ``assignees`` and ``requested_reviewers``, and nested actor copies
    (``milestone.creator``, ``auto_merge.enabled_by``, ``head.user``,
    ``base.user``, ``head.repo.owner``, ``base.repo.owner``).
    """
    out = payload
    for field_name in ("user", "merged_by", "closed_by", "assignee"):
        actor = payload.get(field_name)
        if actor is not None and actor_filter.is_actor_withdrawn(actor):
            if out is payload:
                out = dict(payload)
            out[field_name] = None
    for list_field in ("assignees", "requested_reviewers"):
        kept, changed = _redact_actor_list(payload.get(list_field), actor_filter)
        if changed:
            if out is payload:
                out = dict(payload)
            out[list_field] = kept
    for parent_key, actor_key in (
        ("milestone", "creator"),
        ("auto_merge", "enabled_by"),
        ("head", "user"),
        ("base", "user"),
    ):
        updated_parent = _redact_nested_actor(payload.get(parent_key), actor_key, actor_filter)
        if updated_parent is not None:
            if out is payload:
                out = dict(payload)
            out[parent_key] = updated_parent
    for branch_key in ("head", "base"):
        branch = out.get(branch_key)
        if isinstance(branch, dict):
            updated_repo = _redact_nested_actor(branch.get("repo"), "owner", actor_filter)
            if updated_repo is not None:
                if out is payload:
                    out = dict(payload)
                branch_copy = dict(branch)
                branch_copy["repo"] = updated_repo
                out[branch_key] = branch_copy
    return out


def redact_user_actor(
    payload: dict[str, Any], actor_filter: WithdrawalActorFilter
) -> dict[str, Any]:
    """Return a copy of a payload with a withdrawn top-level ``user`` removed."""
    user = payload.get("user")
    if user is not None and actor_filter.is_actor_withdrawn(user):
        out = dict(payload)
        out["user"] = None
        return out
    return payload


def collect_webhook_actors(payload: dict[str, Any]) -> tuple[set[int], bool]:
    """Collect positive GitHub user IDs and detect missing-ID logins in a webhook."""
    github_ids: set[int] = set()
    has_missing_id = False

    def _visit(actor: Any) -> None:
        nonlocal has_missing_id
        if not isinstance(actor, dict) or is_bot_or_org_actor(actor):
            return
        gh_id = extract_github_user_id(actor)
        if gh_id is not None:
            github_ids.add(gh_id)
        elif actor.get("login"):
            has_missing_id = True

    for field_name in ("sender", "requested_reviewer", "assignee", "member"):
        _visit(payload.get(field_name))
    for list_field in ("requested_reviewers", "assignees"):
        entries = payload.get(list_field)
        if isinstance(entries, list):
            for entry in entries:
                _visit(entry)
    issue = payload.get("issue")
    if isinstance(issue, dict):
        for field_name in ("user", "closed_by", "assignee"):
            _visit(issue.get(field_name))
        assignees = issue.get("assignees")
        if isinstance(assignees, list):
            for entry in assignees:
                _visit(entry)
        milestone = issue.get("milestone")
        if isinstance(milestone, dict):
            _visit(milestone.get("creator"))
    pr = payload.get("pull_request")
    if isinstance(pr, dict):
        for field_name in ("user", "merged_by", "closed_by", "assignee"):
            _visit(pr.get(field_name))
        for list_field in ("assignees", "requested_reviewers"):
            entries = pr.get(list_field)
            if isinstance(entries, list):
                for entry in entries:
                    _visit(entry)
        for parent_key, actor_key in (
            ("milestone", "creator"),
            ("auto_merge", "enabled_by"),
            ("head", "user"),
            ("base", "user"),
        ):
            parent = pr.get(parent_key)
            if isinstance(parent, dict):
                _visit(parent.get(actor_key))
        for branch_key in ("head", "base"):
            branch = pr.get(branch_key)
            if isinstance(branch, dict):
                repo = branch.get("repo")
                if isinstance(repo, dict):
                    _visit(repo.get("owner"))
    for nested_key in ("review", "comment"):
        nested = payload.get(nested_key)
        if isinstance(nested, dict):
            _visit(nested.get("user"))
            if nested_key == "review":
                _visit(nested.get("dismissed_by"))
    repository = payload.get("repository")
    if isinstance(repository, dict):
        _visit(repository.get("owner"))
    installation = payload.get("installation")
    if isinstance(installation, dict):
        _visit(installation.get("suspended_by"))
        account = installation.get("account")
        if (
            isinstance(account, dict)
            and str(account.get("type") or "").casefold() != "organization"
        ):
            _visit(account)
    return github_ids, has_missing_id


def redact_webhook_actors(
    payload: dict[str, Any], actor_filter: WithdrawalActorFilter
) -> dict[str, Any]:
    """Return a copy of a webhook payload with withdrawn actors redacted.

    Covers ``sender``, ``requested_reviewer``, ``assignee``, ``member``, top-level
    ``requested_reviewers``/``assignees``, nested ``issue``, ``pull_request``,
    ``review``, ``comment``, ``repository.owner``, and installation
    ``suspended_by``/non-Organization ``account`` actors. Organization accounts
    and installation routing fields are preserved. Redacted ``issue.closed_by``
    uses ``{}`` so partial-update handling clears existing closer attribution
    instead of treating it as omitted or JSON null.
    """
    out = payload
    for field_name in ("sender", "requested_reviewer", "assignee", "member"):
        actor = payload.get(field_name)
        if actor is not None and actor_filter.is_actor_withdrawn(actor):
            if out is payload:
                out = dict(payload)
            out[field_name] = None
    for list_field in ("requested_reviewers", "assignees"):
        kept, changed = _redact_actor_list(payload.get(list_field), actor_filter)
        if changed:
            if out is payload:
                out = dict(payload)
            out[list_field] = kept
    issue = payload.get("issue")
    if isinstance(issue, dict):
        safe_issue, redacted_fields = redact_issue_actors(issue, actor_filter)
        if safe_issue is not issue:
            if "closed_by" in redacted_fields:
                safe_issue = dict(safe_issue)
                safe_issue["closed_by"] = {}
            if out is payload:
                out = dict(payload)
            out["issue"] = safe_issue
    pr = payload.get("pull_request")
    if isinstance(pr, dict):
        safe_pr = redact_pull_request_actors(pr, actor_filter)
        if safe_pr is not pr:
            if out is payload:
                out = dict(payload)
            out["pull_request"] = safe_pr
    for nested_key in ("review", "comment"):
        nested = payload.get(nested_key)
        if isinstance(nested, dict):
            safe_nested = redact_user_actor(nested, actor_filter)
            if nested_key == "review":
                updated_review = _redact_nested_actor(safe_nested, "dismissed_by", actor_filter)
                if updated_review is not None:
                    safe_nested = updated_review
            if safe_nested is not nested:
                if out is payload:
                    out = dict(payload)
                out[nested_key] = safe_nested
    updated_repo = _redact_nested_actor(payload.get("repository"), "owner", actor_filter)
    if updated_repo is not None:
        if out is payload:
            out = dict(payload)
        out["repository"] = updated_repo
    installation = payload.get("installation")
    if isinstance(installation, dict):
        safe_installation: dict[str, Any] | None = None
        suspended_by = installation.get("suspended_by")
        if suspended_by is not None and actor_filter.is_actor_withdrawn(suspended_by):
            safe_installation = dict(installation)
            safe_installation["suspended_by"] = None
        account = installation.get("account")
        if (
            isinstance(account, dict)
            and str(account.get("type") or "").casefold() != "organization"
            and actor_filter.is_actor_withdrawn(account)
        ):
            if safe_installation is None:
                safe_installation = dict(installation)
            safe_installation["account"] = None
        if safe_installation is not None:
            if out is payload:
                out = dict(payload)
            out["installation"] = safe_installation
    return out
