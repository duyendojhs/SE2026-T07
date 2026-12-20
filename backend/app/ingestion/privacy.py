"""Tenant-scoped consent-withdrawal filtering for ingestion and purge paths.

Uses only existing ``Member`` (retained ``github_id``, current ``login``,
``display_name``) and ``Consent`` (``scope_item="ingestion"``) records — no
persistent login markers, new secrets, or schema migrations.

Identity correlation policy (single authoritative source):
- When a GitHub actor object includes a trustworthy positive integer ``id``
  (``int``, not ``bool``, ``> 0``), matching uses ``Member.github_id`` **only**.
  It never falls back to ``login`` or the purged-tenant guard, so renamed
  accounts stay suppressed and reused logins or unrelated eligible actors with
  valid numeric IDs are preserved.
- When an actor object lacks a trustworthy positive integer ``id`` (login-only,
  malformed/null/bool/string/zero/negative ``id``, or free-text git author):
  - If the tenant has a **purged** withdrawn ingestion member whose original
    ``login`` has been replaced by ``withdrawn-<12hex>``, unresolved login-only
    actors are suppressed (scoped fail-closed) because the original login is no
    longer stored. Aggregates, timestamps, counts, repository relationships,
    and numeric-ID eligible actors remain preserved.
  - If a purged member has explicitly re-granted ingestion consent at
    ``T_regrant``, unresolved login-only events received strictly before
    ``T_regrant`` are likewise suppressed.
  - When no purged withdrawn member exists in the tenant, un-purged withdrawn
    members are still matched case-insensitively by their current ``login`` /
    ``username`` (and ``display_name`` for free-text git author objects),
    preserving unrelated login-only collaborators.
"""

from __future__ import annotations

import hashlib
import hmac
import json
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
from app.models import Consent, Member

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


def compute_marker_key_fingerprint(key_bytes: bytes) -> str:
    """Non-secret domain-separated HMAC-SHA256 fingerprint for a marker key."""
    return hmac.new(
        key_bytes, b"withdrawal-marker-key-fp:v1", hashlib.sha256
    ).hexdigest()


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


def _extract_login_lower(value: Any) -> str | None:
    if isinstance(value, dict):
        raw_login = value.get("login") or value.get("username")
        if isinstance(raw_login, str) and raw_login:
            return raw_login.lower()
    return None


def _extract_name_lower(value: Any) -> str | None:
    if isinstance(value, dict):
        raw_name = value.get("name")
        if isinstance(raw_name, str) and raw_name:
            return raw_name.lower()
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

    withdrawn_github_ids: frozenset[int] = field(default_factory=frozenset)
    withdrawn_unpurged_logins: frozenset[str] = field(default_factory=frozenset)
    withdrawn_unpurged_display_names: frozenset[str] = field(default_factory=frozenset)
    regrant_cutoffs_by_github_id: dict[int, datetime] = field(default_factory=dict)
    regrant_cutoffs_by_login: dict[str, datetime] = field(default_factory=dict)
    regrant_cutoffs_by_display_name: dict[str, datetime] = field(default_factory=dict)
    # True when at least one currently withdrawn member has lost their original
    # login to ``withdrawn-<12hex>``. Suppresses unresolved login-only actors in
    # this tenant without affecting numeric-ID actors or other tenants.
    has_purged_withdrawn_member: bool = False
    # Max active ``granted_at`` across purged members who re-granted consent;
    # suppresses unresolved login-only events received strictly before it.
    purged_login_only_cutoff: datetime | None = None

    @property
    def is_empty(self) -> bool:
        return not (
            self.withdrawn_github_ids
            or self.withdrawn_unpurged_logins
            or self.withdrawn_unpurged_display_names
            or self.regrant_cutoffs_by_github_id
            or self.regrant_cutoffs_by_login
            or self.regrant_cutoffs_by_display_name
            or self.has_purged_withdrawn_member
            or self.purged_login_only_cutoff is not None
        )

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

        login_lower = _extract_login_lower(actor)
        if login_lower is not None:
            if login_lower in self.withdrawn_unpurged_logins:
                return True
            cutoff = self.regrant_cutoffs_by_login.get(login_lower)
            if self._is_before_cutoff(cutoff, event_received_at):
                return True

        if include_free_text_name:
            name_lower = _extract_name_lower(actor)
            if name_lower is not None:
                if (
                    name_lower in self.withdrawn_unpurged_logins
                    or name_lower in self.withdrawn_unpurged_display_names
                ):
                    return True
                cutoff = self.regrant_cutoffs_by_login.get(
                    name_lower
                ) or self.regrant_cutoffs_by_display_name.get(name_lower)
                if self._is_before_cutoff(cutoff, event_received_at):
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

    withdrawn_ids: set[int] = set()
    withdrawn_logins: set[str] = set()
    withdrawn_names: set[str] = set()
    regrant_ids: dict[int, datetime] = {}
    regrant_logins: dict[str, datetime] = {}
    regrant_names: dict[str, datetime] = {}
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
                    regrant_logins[member.login.lower()] = latest_grant
                if has_real_name and member.display_name is not None:
                    regrant_names[member.display_name.lower()] = latest_grant
                if is_placeholder:
                    purged_cutoffs.append(latest_grant)
        else:
            withdrawn_ids.add(member.github_id)
            if is_placeholder:
                has_purged_withdrawn = True
            elif has_real_login:
                withdrawn_logins.add(member.login.lower())
            if has_real_name and member.display_name is not None:
                withdrawn_names.add(member.display_name.lower())

    return WithdrawalFilter(
        withdrawn_github_ids=frozenset(withdrawn_ids),
        withdrawn_unpurged_logins=frozenset(withdrawn_logins),
        withdrawn_unpurged_display_names=frozenset(withdrawn_names),
        regrant_cutoffs_by_github_id=regrant_ids,
        regrant_cutoffs_by_login=regrant_logins,
        regrant_cutoffs_by_display_name=regrant_names,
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
