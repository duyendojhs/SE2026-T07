"""Tenant-scoped consent-withdrawal filtering for ingestion and purge paths.

Uses ``Member`` (retained ``github_id``, current ``login``, ``display_name``),
``Consent`` (``scope_item="ingestion"``), and tenant-scoped keyed HMAC-SHA256
``WithdrawalLoginMarker`` records created before a purged member's login is
replaced with ``withdrawn-<12hex>``.

Identity correlation policy (single authoritative source):
- When a GitHub actor object includes a trustworthy positive integer ``id``
  (``int``, not ``bool``, ``> 0``), matching uses ``Member.github_id`` **only**.
  It never falls back to ``login`` or the purged-tenant guard, so renamed
  accounts stay suppressed and reused logins or unrelated eligible actors with
  valid numeric IDs are preserved.
- When an actor object lacks a trustworthy positive integer ``id`` (login-only,
  malformed/null/bool/string/zero/negative ``id``, or free-text git author):
  - If the tenant has a **purged** withdrawn ingestion member whose original
    ``login`` has been replaced by ``withdrawn-<12hex>`` **and** lacks a
    verifiable active HMAC marker (missing historical marker, missing/invalid
    key, or key fingerprint mismatch), unresolved login-only actors are
    suppressed (scoped fail-closed). Aggregates, timestamps, counts, repository
    relationships, and numeric-ID eligible actors remain preserved.
  - When verifiable active HMAC markers exist for every purged withdrawn
    member, matching compares tenant-scoped HMAC-SHA256 digests so withdrawn
    logins stay suppressed while unrelated login-only collaborators remain
    preserved.
  - Un-purged withdrawn members are matched case-insensitively by current
    ``login`` / ``username`` (and ``display_name`` for free-text git nodes).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast

from sqlmodel import Session, select

from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_INGESTION,
    lock_tenant_members,
)
from app.core.config import settings
from app.models import Consent, Member, WithdrawalLoginMarker

# Keys whose value is a GitHub actor object or list of actor objects.
_ACTOR_DICT_KEYS: frozenset[str] = frozenset(
    {
        "user",
        "sender",
        "closed_by",
        "merged_by",
        "author",
        "committer",
        "creator",
        "owner",
        "assignee",
        "requested_reviewer",
        "member",
        "dismissed_by",
        "suspended_by",
    }
)
_ACTOR_LIST_KEYS: frozenset[str] = frozenset(
    {
        "assignees",
        "requested_reviewers",
    }
)
_WITHDRAWN_LOGIN_PREFIX = "withdrawn-"
_KEY_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
_MIN_MARKER_SECRET_LEN = 16
logger = logging.getLogger(__name__)


class WithdrawalMarkerKeyError(RuntimeError):
    """Raised when purge cannot persist a required HMAC login marker safely."""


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
        elif not _KEY_ID_RE.match(current_key_id):
            errors.append("current_key_id_invalid")
        else:
            secret_bytes = current_secret.encode("utf-8")
            if len(secret_bytes) < _MIN_MARKER_SECRET_LEN:
                errors.append("current_secret_too_short")
            else:
                ring[current_key_id] = secret_bytes
                fingerprints[current_key_id] = compute_marker_key_fingerprint(
                    secret_bytes
                )

    raw_prev = settings.withdrawal_marker_previous_secrets
    if raw_prev is not None and raw_prev != "":
        try:
            parsed = json.loads(raw_prev)
        except json.JSONDecodeError:
            errors.append("previous_secrets_invalid_json")
            parsed = None
        if parsed is not None and not isinstance(parsed, dict):
            errors.append("previous_secrets_not_object")
        elif isinstance(parsed, dict):
            seen_prev_ids: set[str] = set()
            for key_id, secret_val in parsed.items():
                if not isinstance(key_id, str) or not _KEY_ID_RE.match(key_id):
                    errors.append("previous_key_id_invalid")
                    continue
                if key_id in ring or key_id in seen_prev_ids:
                    errors.append(f"duplicate_key_id:{key_id}")
                    # Invalidate any shadowed key_id so read path fails closed
                    # rather than silently trusting the wrong secret bytes.
                    ring.pop(key_id, None)
                    fingerprints.pop(key_id, None)
                    continue
                seen_prev_ids.add(key_id)
                if not isinstance(secret_val, str):
                    errors.append(f"previous_secret_invalid_type:{key_id}")
                    continue
                if secret_val != secret_val.strip():
                    errors.append(f"previous_secret_whitespace:{key_id}")
                    continue
                secret_bytes = secret_val.encode("utf-8")
                if len(secret_bytes) < _MIN_MARKER_SECRET_LEN:
                    errors.append(f"previous_secret_too_short:{key_id}")
                    continue
                ring[key_id] = secret_bytes
                fingerprints[key_id] = compute_marker_key_fingerprint(secret_bytes)
    return ring, fingerprints, errors


def load_withdrawal_marker_key_ring() -> dict[str, bytes]:
    """Load valid active and retained previous HMAC keys without leaking secrets."""
    ring, _fps, errors = _parse_marker_key_ring()
    if errors:
        logger.error(
            "withdrawal marker key ring validation errors: %s",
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
    secret_bytes = secret.encode("utf-8")
    if len(secret_bytes) < _MIN_MARKER_SECRET_LEN:
        raise WithdrawalMarkerKeyError(
            "withdrawal_marker_hmac_secret is shorter than minimum length"
        )
    if not _KEY_ID_RE.match(key_id):
        raise WithdrawalMarkerKeyError("withdrawal_marker_key_id is invalid")
    ring, _fps, errors = _parse_marker_key_ring()
    if errors or key_id not in ring:
        raise WithdrawalMarkerKeyError(
            "withdrawal marker key ring configuration is invalid"
        )
    return key_id, secret_bytes


def verify_marker_key_fingerprint_compatibility(
    session: Session, *, key_id: str, key_fingerprint: str
) -> None:
    """Reject writing a marker if ``key_id`` is already bound to another key."""
    rows = session.exec(
        select(WithdrawalLoginMarker.key_fingerprint)
        .where(WithdrawalLoginMarker.key_id == key_id)
        .distinct()
        .execution_options(populate_existing=True)
    ).all()
    for stored_fp in rows:
        if stored_fp is None or not hmac.compare_digest(stored_fp, key_fingerprint):
            logger.error(
                "withdrawal marker key_fingerprint mismatch for key_id=%s", key_id
            )
            raise WithdrawalMarkerKeyError(
                "withdrawal marker key_fingerprint mismatch for configured key_id"
            )


def check_withdrawal_marker_key_integrity(session: Session) -> dict[str, Any]:
    """Zero-PII, zero-secret preflight check for marker key ring and stored rows."""
    ring, fps, errors = _parse_marker_key_ring()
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
    blocking = bool(errors or missing_key_ids or mismatched_key_ids)
    return {
        "status": "blocked" if blocking else "pass",
        "key_ring_error_count": len(errors),
        "key_ring_errors": sorted(set(errors)),
        "missing_key_ids": sorted(missing_key_ids),
        "mismatched_key_ids": sorted(mismatched_key_ids),
        "active_distinct_keys": len(active_rows),
    }


def is_withdrawn_placeholder_login(login: str | None) -> bool:
    """Return True when ``login`` is the anonymized post-purge placeholder."""
    if not login or not login.startswith(_WITHDRAWN_LOGIN_PREFIX):
        return False
    suffix = login[len(_WITHDRAWN_LOGIN_PREFIX) :]
    return len(suffix) == 12 and all(ch in "0123456789abcdef" for ch in suffix)


def _extract_trusted_github_id(value: Any) -> int | None:
    """Return a positive integer GitHub user ID, or ``None`` if absent/malformed."""
    if isinstance(value, dict):
        raw_id = value.get("id")
        if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
            return raw_id
    return None


def _extract_login_candidates_lower(value: Any) -> tuple[str, ...]:
    """Extract all distinct normalized values from ``login`` and ``username``."""
    if not isinstance(value, dict):
        return ()
    out: list[str] = []
    for key in ("login", "username"):
        raw = value.get(key)
        if isinstance(raw, str):
            norm = raw.strip().lower()
            if norm and norm not in out:
                out.append(norm)
    return tuple(out)


def _extract_name_lower(value: Any) -> str | None:
    if isinstance(value, dict):
        raw_name = value.get("name")
        if isinstance(raw_name, str):
            norm = raw_name.strip().lower()
            return norm or None
    return None


def _normalize_dt(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


@dataclass(frozen=True)
class WithdrawalFilter:
    """Point-in-time snapshot of withdrawn ingestion members for one tenant."""

    tenant_id: uuid.UUID | None = None
    withdrawn_github_ids: frozenset[int] = field(default_factory=frozenset)
    withdrawn_unpurged_logins: frozenset[str] = field(default_factory=frozenset)
    withdrawn_unpurged_display_names: frozenset[str] = field(default_factory=frozenset)
    withdrawn_login_markers: frozenset[tuple[str, str]] = field(default_factory=frozenset)
    regrant_cutoffs_by_github_id: dict[int, datetime] = field(default_factory=dict)
    regrant_cutoffs_by_login: dict[str, datetime] = field(default_factory=dict)
    regrant_cutoffs_by_display_name: dict[str, datetime] = field(default_factory=dict)
    regrant_cutoffs_by_login_marker: dict[tuple[str, str], datetime] = field(
        default_factory=dict
    )
    active_marker_key_ids: frozenset[str] = field(default_factory=frozenset)
    marker_key_ring: dict[str, bytes] = field(default_factory=dict, repr=False)
    # True when at least one currently withdrawn member has lost their original
    # login to ``withdrawn-<12hex>`` without a verifiable active HMAC marker.
    has_purged_withdrawn_member: bool = False
    # Max active ``granted_at`` across purged members lacking a verifiable
    # marker who re-granted consent.
    purged_login_only_cutoff: datetime | None = None

    @property
    def is_empty(self) -> bool:
        return not (
            self.withdrawn_github_ids
            or self.withdrawn_unpurged_logins
            or self.withdrawn_unpurged_display_names
            or self.withdrawn_login_markers
            or self.regrant_cutoffs_by_github_id
            or self.regrant_cutoffs_by_login
            or self.regrant_cutoffs_by_display_name
            or self.regrant_cutoffs_by_login_marker
            or self.has_purged_withdrawn_member
            or self.purged_login_only_cutoff is not None
        )

    def _matches_marker_set(
        self, candidate_lower: str, markers: frozenset[tuple[str, str]]
    ) -> bool:
        if self.tenant_id is None or not markers or not self.active_marker_key_ids:
            return False
        for key_id in self.active_marker_key_ids:
            key_bytes = self.marker_key_ring.get(key_id)
            if key_bytes is None:
                continue
            digest = compute_login_marker_hmac(key_bytes, self.tenant_id, candidate_lower)
            for mk_id, mk_digest in markers:
                if mk_id == key_id and hmac.compare_digest(mk_digest, digest):
                    return True
        return False

    def _is_marker_before_cutoff(
        self, candidate_lower: str, event_received_at: datetime | None
    ) -> bool:
        if (
            self.tenant_id is None
            or not self.regrant_cutoffs_by_login_marker
            or not self.active_marker_key_ids
        ):
            return False
        for key_id in self.active_marker_key_ids:
            key_bytes = self.marker_key_ring.get(key_id)
            if key_bytes is None:
                continue
            digest = compute_login_marker_hmac(key_bytes, self.tenant_id, candidate_lower)
            for (mk_id, mk_digest), cutoff in self.regrant_cutoffs_by_login_marker.items():
                if (
                    mk_id == key_id
                    and hmac.compare_digest(mk_digest, digest)
                    and self._is_before_cutoff(cutoff, event_received_at)
                ):
                    return True
        return False

    def _is_before_cutoff(
        self,
        cutoff: datetime | None,
        event_received_at: datetime | None,
    ) -> bool:
        if cutoff is None or event_received_at is None:
            return False
        norm_event = _normalize_dt(event_received_at)
        norm_cutoff = _normalize_dt(cutoff)
        assert norm_event is not None and norm_cutoff is not None
        return norm_event < norm_cutoff

    def should_suppress_unresolved_login_only(
        self, *, event_received_at: datetime | None = None
    ) -> bool:
        """Return True when unresolved login-only actors must be suppressed."""
        if self.has_purged_withdrawn_member:
            return True
        return self._is_before_cutoff(self.purged_login_only_cutoff, event_received_at)

    def is_actor_suppressed(
        self,
        actor: Any,
        *,
        event_received_at: datetime | None = None,
        include_free_text_name: bool = False,
    ) -> bool:
        """Single authoritative check for GitHub actor and git-author dicts."""
        if not isinstance(actor, dict):
            return False
        actor_id = _extract_trusted_github_id(actor)
        if actor_id is not None:
            # Strict numeric-ID correlation: never fall back to login or the
            # purged-tenant login-only guard.
            if actor_id in self.withdrawn_github_ids:
                return True
            cutoff = self.regrant_cutoffs_by_github_id.get(actor_id)
            return self._is_before_cutoff(cutoff, event_received_at)

        if self.should_suppress_unresolved_login_only(
            event_received_at=event_received_at
        ):
            return True

        for login_lower in _extract_login_candidates_lower(actor):
            if login_lower in self.withdrawn_unpurged_logins:
                return True
            if self._matches_marker_set(login_lower, self.withdrawn_login_markers):
                return True
            cutoff = self.regrant_cutoffs_by_login.get(login_lower)
            if self._is_before_cutoff(cutoff, event_received_at):
                return True
            if self._is_marker_before_cutoff(login_lower, event_received_at):
                return True

        if include_free_text_name:
            name_lower = _extract_name_lower(actor)
            if name_lower is not None:
                if (
                    name_lower in self.withdrawn_unpurged_logins
                    or name_lower in self.withdrawn_unpurged_display_names
                ):
                    return True
                if self._matches_marker_set(name_lower, self.withdrawn_login_markers):
                    return True
                cutoff = self.regrant_cutoffs_by_login.get(
                    name_lower
                ) or self.regrant_cutoffs_by_display_name.get(name_lower)
                if self._is_before_cutoff(cutoff, event_received_at):
                    return True
                if self._is_marker_before_cutoff(name_lower, event_received_at):
                    return True

        return False

    def is_free_text_git_name_suppressed(
        self,
        name: str | None,
        *,
        event_received_at: datetime | None = None,
    ) -> bool:
        """Check a free-text git author name string against the same policy."""
        if not name:
            return False
        return self.is_actor_suppressed(
            {"name": name},
            event_received_at=event_received_at,
            include_free_text_name=True,
        )


def filter_for_single_member(
    *,
    github_id: int,
    login: str | None,
    display_name: str | None = None,
) -> WithdrawalFilter:
    """Build a targeted filter for purging one member's historical RawEvents."""
    logins: set[str] = set()
    names: set[str] = set()
    if login and not is_withdrawn_placeholder_login(login):
        logins.add(login.lower())
    if display_name and not is_withdrawn_placeholder_login(display_name):
        names.add(display_name.lower())
    return WithdrawalFilter(
        withdrawn_github_ids=frozenset({github_id}),
        withdrawn_unpurged_logins=frozenset(logins),
        withdrawn_unpurged_display_names=frozenset(names),
    )


def load_withdrawal_filter(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    lock_members: bool = False,
    version: int = CONSENT_VERSION,
) -> WithdrawalFilter:
    """Load current tenant-scoped ingestion withdrawal state.

    When ``lock_members=True``, acquires ``FOR UPDATE`` row locks on the
    tenant's ``Member`` rows in ascending ``Member.id`` order first (matching
    the global lock order with ``execute_member_purge`` and ``consents`` to
    prevent deadlocks and lost purges on PostgreSQL).
    """
    if lock_members:
        members = lock_tenant_members(session, tenant_id)
    else:
        members = list(
            session.exec(
                select(Member)
                .where(Member.tenant_id == tenant_id)
                .order_by(cast(Any, Member.id).asc())
                .execution_options(populate_existing=True)
            ).all()
        )
    if not members:
        return WithdrawalFilter()

    consents = list(
        session.exec(
            select(Consent)
            .where(
                Consent.tenant_id == tenant_id,
                Consent.scope_item == SCOPE_INGESTION,
                Consent.consent_version == version,
            )
            .execution_options(populate_existing=True)
        ).all()
    )
    by_member: dict[uuid.UUID, list[Consent]] = {}
    for row in consents:
        by_member.setdefault(row.member_id, []).append(row)

    key_ring, key_fingerprints, key_ring_errors = _parse_marker_key_ring()
    if key_ring_errors:
        logger.error(
            "withdrawal marker key ring validation errors: %s",
            ",".join(sorted(set(key_ring_errors))),
        )
    marker_rows = list(
        session.exec(
            select(WithdrawalLoginMarker)
            .where(
                WithdrawalLoginMarker.tenant_id == tenant_id,
                WithdrawalLoginMarker.retired_at == None,
            )
            .execution_options(populate_existing=True)
        ).all()
    )
    markers_by_member: dict[uuid.UUID, list[WithdrawalLoginMarker]] = {}
    for marker in marker_rows:
        markers_by_member.setdefault(marker.member_id, []).append(marker)

    def _is_marker_verifiable(marker: WithdrawalLoginMarker) -> bool:
        expected_fp = key_fingerprints.get(marker.key_id)
        if marker.key_id not in key_ring or expected_fp is None:
            return False
        stored_fp = marker.key_fingerprint
        if not stored_fp or not hmac.compare_digest(expected_fp, stored_fp):
            logger.error(
                "withdrawal marker key_fingerprint mismatch for key_id=%s",
                marker.key_id,
            )
            return False
        return True

    withdrawn_ids: set[int] = set()
    withdrawn_logins: set[str] = set()
    withdrawn_names: set[str] = set()
    withdrawn_markers: set[tuple[str, str]] = set()
    regrant_ids: dict[int, datetime] = {}
    regrant_logins: dict[str, datetime] = {}
    regrant_names: dict[str, datetime] = {}
    regrant_markers: dict[tuple[str, str], datetime] = {}
    active_key_ids: set[str] = set()
    has_purged_withdrawn = False
    purged_cutoffs: list[datetime] = []

    for member in members:
        history = by_member.get(member.id)
        if not history:
            continue
        active_rows = [row for row in history if row.withdrawn_at is None]
        withdrawn_rows = [row for row in history if row.withdrawn_at is not None]
        if not withdrawn_rows:
            continue
        is_placeholder = is_withdrawn_placeholder_login(member.login)
        has_real_login = bool(member.login and not is_placeholder)
        has_real_name = bool(
            member.display_name and not is_withdrawn_placeholder_login(member.display_name)
        )
        member_markers = markers_by_member.get(member.id, [])
        verifiable_markers = [m for m in member_markers if _is_marker_verifiable(m)]
        has_unverifiable_marker = len(verifiable_markers) < len(member_markers)
        if active_rows:
            grant_times = [
                ts
                for r in active_rows
                if r.granted_at is not None
                and (ts := _normalize_dt(r.granted_at)) is not None
            ]
            latest_grant = max(grant_times, default=None)
            if latest_grant is not None:
                regrant_ids[member.github_id] = latest_grant
                if has_real_login:
                    regrant_logins[member.login.strip().lower()] = latest_grant
                if has_real_name and member.display_name is not None:
                    regrant_names[member.display_name.strip().lower()] = latest_grant
                for m in verifiable_markers:
                    pair = (m.key_id, m.login_hmac)
                    prev = regrant_markers.get(pair)
                    if prev is None or latest_grant > prev:
                        regrant_markers[pair] = latest_grant
                    active_key_ids.add(m.key_id)
                if is_placeholder and (not verifiable_markers or has_unverifiable_marker):
                    purged_cutoffs.append(latest_grant)
        else:
            withdrawn_ids.add(member.github_id)
            if is_placeholder:
                if verifiable_markers and not has_unverifiable_marker:
                    for m in verifiable_markers:
                        withdrawn_markers.add((m.key_id, m.login_hmac))
                        active_key_ids.add(m.key_id)
                else:
                    # Missing historical marker or rotated-out/unavailable key -> fail closed.
                    has_purged_withdrawn = True
            elif has_real_login:
                withdrawn_logins.add(member.login.strip().lower())
                for m in verifiable_markers:
                    withdrawn_markers.add((m.key_id, m.login_hmac))
                    active_key_ids.add(m.key_id)
            if has_real_name and member.display_name is not None:
                withdrawn_names.add(member.display_name.strip().lower())

    return WithdrawalFilter(
        tenant_id=tenant_id,
        withdrawn_github_ids=frozenset(withdrawn_ids),
        withdrawn_unpurged_logins=frozenset(withdrawn_logins),
        withdrawn_unpurged_display_names=frozenset(withdrawn_names),
        withdrawn_login_markers=frozenset(withdrawn_markers),
        regrant_cutoffs_by_github_id=regrant_ids,
        regrant_cutoffs_by_login=regrant_logins,
        regrant_cutoffs_by_display_name=regrant_names,
        regrant_cutoffs_by_login_marker=regrant_markers,
        active_marker_key_ids=frozenset(active_key_ids),
        marker_key_ring=key_ring,
        has_purged_withdrawn_member=has_purged_withdrawn,
        purged_login_only_cutoff=max(purged_cutoffs, default=None),
    )


def _minimize_git_identity_node(
    node: dict[str, Any], *, drop_handles: bool = False
) -> tuple[dict[str, Any] | None, bool]:
    """Drop unsupported free-text git ``name``/``email`` (and handles when requested).

    Preserves non-personal keys such as ``date``/``timestamp``. Collapses an
    empty result dict to ``None``.
    """
    keys_to_drop = (
        ("name", "email", "username", "login")
        if drop_handles
        else ("name", "email")
    )
    changed = False
    out = dict(node)
    for key in keys_to_drop:
        if key in out:
            out.pop(key, None)
            changed = True
    if not out:
        return None, True
    return (out, True) if changed else (node, False)


def redact_payload_for_withdrawal(
    payload: Any,
    wf: WithdrawalFilter,
    *,
    event_received_at: datetime | None = None,
) -> tuple[Any, bool]:
    """Recursively redact suppressed member identifiers from a cleaned payload.

    Returns ``(new_payload, changed)``. Preserves non-personal aggregate fields
    (timestamps, numbers, labels, states, titles, commit SHAs) and eligible
    numeric-ID actors in the same payload.
    """
    if wf.is_empty:
        return payload, False
    if isinstance(payload, list):
        new_list: list[Any] = []
        changed = False
        for item in payload:
            sub, sub_changed = redact_payload_for_withdrawal(
                item, wf, event_received_at=event_received_at
            )
            if sub_changed:
                changed = True
            new_list.append(sub)
        return (new_list, True) if changed else (payload, False)
    if not isinstance(payload, dict):
        return payload, False

    changed = False
    new_dict: dict[str, Any] = {}

    scrub_nested_git_author = wf.is_actor_suppressed(
        payload.get("author"),
        event_received_at=event_received_at,
        include_free_text_name=True,
    )
    scrub_nested_git_committer = wf.is_actor_suppressed(
        payload.get("committer"),
        event_received_at=event_received_at,
        include_free_text_name=True,
    )

    for key, value in payload.items():
        if key in _ACTOR_LIST_KEYS and isinstance(value, list):
            kept: list[Any] = []
            list_changed = False
            for item in value:
                if isinstance(item, dict) and wf.is_actor_suppressed(
                    item, event_received_at=event_received_at
                ):
                    list_changed = True
                    continue
                sub, sub_changed = redact_payload_for_withdrawal(
                    item, wf, event_received_at=event_received_at
                )
                if sub_changed:
                    list_changed = True
                kept.append(sub)
            if list_changed:
                changed = True
                new_dict[key] = kept
            else:
                new_dict[key] = value
        elif key in _ACTOR_DICT_KEYS and isinstance(value, dict):
            if wf.is_actor_suppressed(
                value,
                event_received_at=event_received_at,
                include_free_text_name=True,
            ):
                if "date" in value and value.get("date") is not None:
                    date_only = {"date": value["date"]}
                    if value == date_only:
                        new_dict[key] = value
                    else:
                        changed = True
                        new_dict[key] = date_only
                else:
                    changed = True
                    new_dict[key] = None
            else:
                sub, sub_changed = redact_payload_for_withdrawal(
                    value, wf, event_received_at=event_received_at
                )
                if sub_changed:
                    changed = True
                new_dict[key] = sub
        elif key == "installation" and isinstance(value, dict):
            # Scope ``account`` handling strictly to ``installation`` objects
            # so non-installation objects named ``account`` are untouched.
            inst_copy: dict[str, Any] = {}
            inst_changed = False
            for sub_key, sub_val in value.items():
                if sub_key == "account" and isinstance(sub_val, dict):
                    acct_type = sub_val.get("type")
                    is_org = isinstance(acct_type, str) and acct_type == "Organization"
                    if is_org:
                        inst_copy[sub_key] = sub_val
                    elif wf.is_actor_suppressed(
                        sub_val, event_received_at=event_received_at
                    ):
                        inst_changed = True
                        inst_copy[sub_key] = None
                    else:
                        inst_copy[sub_key] = sub_val
                else:
                    sub_wrapped, sub_changed = redact_payload_for_withdrawal(
                        {sub_key: sub_val}, wf, event_received_at=event_received_at
                    )
                    if sub_changed:
                        inst_changed = True
                        inst_copy[sub_key] = sub_wrapped[sub_key]
                    else:
                        inst_copy[sub_key] = sub_val
            if inst_changed:
                changed = True
                new_dict[key] = inst_copy
            else:
                new_dict[key] = value
        elif key == "pusher" and isinstance(value, dict):
            if wf.is_actor_suppressed(
                value,
                event_received_at=event_received_at,
                include_free_text_name=True,
            ):
                changed = True
                new_dict[key] = None
            else:
                minimized, min_changed = _minimize_git_identity_node(value)
                if minimized is None:
                    changed = True
                    new_dict[key] = None
                else:
                    sub, sub_changed = redact_payload_for_withdrawal(
                        minimized, wf, event_received_at=event_received_at
                    )
                    if min_changed or sub_changed:
                        changed = True
                    new_dict[key] = sub
        elif key in ("commit", "head_commit") and isinstance(value, dict):
            commit_copy = dict(value)
            commit_changed = False
            for git_key, force_scrub in (
                ("author", scrub_nested_git_author),
                ("committer", scrub_nested_git_committer),
            ):
                git_val = commit_copy.get(git_key)
                if isinstance(git_val, dict):
                    is_suppressed = force_scrub or wf.is_actor_suppressed(
                        git_val,
                        event_received_at=event_received_at,
                        include_free_text_name=True,
                    )
                    minimized, m_changed = _minimize_git_identity_node(
                        git_val, drop_handles=is_suppressed
                    )
                    if m_changed:
                        commit_copy[git_key] = minimized
                        commit_changed = True
            for sub_key, sub_val in list(commit_copy.items()):
                if sub_key in ("author", "committer"):
                    continue
                sub_red, sub_changed = redact_payload_for_withdrawal(
                    sub_val, wf, event_received_at=event_received_at
                )
                if sub_changed:
                    commit_copy[sub_key] = sub_red
                    commit_changed = True
            if commit_changed:
                changed = True
                new_dict[key] = commit_copy
            else:
                new_dict[key] = value
        elif key == "commits" and isinstance(value, list):
            new_commits: list[Any] = []
            commits_changed = False
            for item in value:
                if not isinstance(item, dict):
                    sub, sub_changed = redact_payload_for_withdrawal(
                        item, wf, event_received_at=event_received_at
                    )
                    if sub_changed:
                        commits_changed = True
                    new_commits.append(sub)
                    continue
                item_copy = dict(item)
                item_changed = False
                for git_key in ("author", "committer"):
                    git_val = item_copy.get(git_key)
                    if isinstance(git_val, dict):
                        is_suppressed = wf.is_actor_suppressed(
                            git_val,
                            event_received_at=event_received_at,
                            include_free_text_name=True,
                        )
                        minimized, m_changed = _minimize_git_identity_node(
                            git_val, drop_handles=is_suppressed
                        )
                        if m_changed:
                            item_copy[git_key] = minimized
                            item_changed = True
                for sub_key, sub_val in list(item_copy.items()):
                    if sub_key in ("author", "committer"):
                        continue
                    sub_red, sub_changed = redact_payload_for_withdrawal(
                        sub_val, wf, event_received_at=event_received_at
                    )
                    if sub_changed:
                        item_copy[sub_key] = sub_red
                        item_changed = True
                if item_changed:
                    commits_changed = True
                    new_commits.append(item_copy)
                else:
                    new_commits.append(item)
            if commits_changed:
                changed = True
                new_dict[key] = new_commits
            else:
                new_dict[key] = value
        else:
            sub, sub_changed = redact_payload_for_withdrawal(
                value, wf, event_received_at=event_received_at
            )
            if sub_changed:
                changed = True
            new_dict[key] = sub

    return (new_dict, True) if changed else (payload, False)


def canonical_payload_hash(payload: dict[str, Any]) -> str:
    """Compute SHA-256 over the canonical JSON of the retained payload."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
