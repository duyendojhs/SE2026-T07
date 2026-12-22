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
from typing import Any, cast

from sqlalchemy import text
from sqlmodel import Session, select

from app.consents.service import (
    ingestion_authorization_state,
    lock_members_in_order,
    lock_tenants,
)
from app.core.config import settings
from app.models import Member, WithdrawalLoginMarker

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


def compute_login_marker_hmac(
    key_bytes: bytes, tenant_id: uuid.UUID, normalized_login: str
) -> str:
    """Length-prefixed tenant-scoped HMAC-SHA256 hex digest (64 lowercase chars)."""
    message = (
        _lp(b"withdrawal-login-marker:v1")
        + _lp(str(tenant_id).encode("ascii"))
        + _lp(normalized_login.encode("utf-8"))
    )
    return hmac.new(key_bytes, message, hashlib.sha256).hexdigest()


def compute_marker_key_fingerprint(key_bytes: bytes) -> str:
    """Non-secret domain-separated HMAC-SHA256 fingerprint for a marker key."""
    return hmac.new(
        key_bytes, b"withdrawal-marker-key-fp:v1", hashlib.sha256
    ).hexdigest()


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
                    fingerprints[current_key_id] = compute_marker_key_fingerprint(
                        secret_bytes
                    )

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
        raise WithdrawalMarkerKeyError(
            "withdrawal_marker_hmac_secret is not configured"
        )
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
        raise WithdrawalMarkerKeyError(
            "withdrawal marker key ring configuration is invalid"
        )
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
            logger.error(
                "withdrawal marker key_fingerprint mismatch for configured key_id"
            )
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
        if row_key_id in ring and row_key_id in fps and (
            row_fp is None or not hmac.compare_digest(fps[row_key_id], row_fp)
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
            "withdrawal marker key readiness failed: "
            + ",".join(sorted(set(reasons)))
        )
    logger.info(
        "withdrawal marker key readiness passed (key_id=%s, fingerprint=%s, active_keys=%d, retired_keys=%d)",
        report["active_key_id"],
        report["active_key_fingerprint"],
        report["active_distinct_keys"],
        report["retired_distinct_keys"],
    )
    return report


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
    """Lock tenant and matching members in order and return withdrawn IDs.

    Must only be called outside network I/O. Preserves the global lock order:
    ``Tenant (FOR NO KEY UPDATE) -> Member (FOR UPDATE, ascending id)``.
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
        return set()
    locked_members = lock_members_in_order(
        session, [(tenant_id, member_id) for member_id, _gh_id in matched]
    )
    withdrawn: set[int] = set()
    for member in locked_members:
        if (
            ingestion_authorization_state(session, tenant_id, member.id)
            == "withdrawn"
        ):
            withdrawn.add(member.github_id)
    return withdrawn


def _strip_nested_git_identity(
    commit: dict[str, Any], role: str
) -> dict[str, Any]:
    nested = commit.get(role)
    if not isinstance(nested, dict):
        return commit
    commit_copy = dict(commit)
    commit_copy[role] = {
        key: value
        for key, value in nested.items()
        if key not in ("name", "email")
    }
    return commit_copy


def commit_blocked_roles(
    payload: dict[str, Any], blocked_github_ids: set[int]
) -> set[str]:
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


def redact_commit_actors(
    payload: dict[str, Any], blocked_github_ids: set[int]
) -> dict[str, Any]:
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
