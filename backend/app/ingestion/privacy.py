"""Tenant-scoped consent-withdrawal filtering for ingestion and purge paths.

Uses only existing ``Member`` (retained ``github_id``, current ``login``,
``display_name``) and ``Consent`` (``scope_item="ingestion"``) records — no
new persistent identifiers or schema migrations.

Identity correlation rules:
- When a GitHub actor object includes a numeric ``id`` (int, not bool),
  matching uses ``Member.github_id`` **only**. It never falls back to
  ``login``, so renamed accounts stay suppressed and reused logins belonging
  to a different GitHub account are never falsely suppressed.
- When an actor object omits numeric ``id`` (login-only payload), matching
  can only consult un-purged withdrawn members whose original ``login`` is
  still present on ``Member`` (i.e. not replaced with ``withdrawn-<hash>``).
  Correlating a login-only payload to an already-purged member requires an
  explicitly approved storage decision and is intentionally not guessed here.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from sqlmodel import Session, select

from app.consents.service import CONSENT_VERSION, SCOPE_INGESTION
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
    }
)
_ACTOR_LIST_KEYS: frozenset[str] = frozenset(
    {
        "assignees",
        "requested_reviewers",
    }
)
_WITHDRAWN_LOGIN_PREFIX = "withdrawn-"


def is_withdrawn_placeholder_login(login: str | None) -> bool:
    """Return True when ``login`` is the anonymized post-purge placeholder."""
    if not login or not login.startswith(_WITHDRAWN_LOGIN_PREFIX):
        return False
    suffix = login[len(_WITHDRAWN_LOGIN_PREFIX) :]
    return len(suffix) == 12 and all(ch in "0123456789abcdef" for ch in suffix)


def _extract_int_id(value: Any) -> int | None:
    if isinstance(value, dict):
        raw_id = value.get("id")
        if isinstance(raw_id, int) and not isinstance(raw_id, bool):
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
        from datetime import UTC

        return value.replace(tzinfo=UTC)
    return value


@dataclass(frozen=True)
class WithdrawalFilter:
    """Point-in-time snapshot of withdrawn ingestion members for one tenant."""

    withdrawn_github_ids: frozenset[int] = field(default_factory=frozenset)
    withdrawn_unpurged_logins: frozenset[str] = field(default_factory=frozenset)
    withdrawn_unpurged_display_names: frozenset[str] = field(default_factory=frozenset)
    # Active re-grants that follow an earlier withdrawal: events received strictly
    # before ``granted_at`` must not resurrect pre-re-grant personal identifiers.
    regrant_cutoffs_by_github_id: dict[int, datetime] = field(default_factory=dict)
    regrant_cutoffs_by_login: dict[str, datetime] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not (
            self.withdrawn_github_ids
            or self.withdrawn_unpurged_logins
            or self.regrant_cutoffs_by_github_id
            or self.regrant_cutoffs_by_login
        )

    def _is_before_regrant(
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

    def is_actor_suppressed(
        self,
        actor: Any,
        *,
        event_received_at: datetime | None = None,
    ) -> bool:
        """Return True if a GitHub actor dict belongs to a suppressed member."""
        if not isinstance(actor, dict):
            return False
        actor_id = _extract_int_id(actor)
        if actor_id is not None:
            # Strict numeric-ID correlation: never fall back to login.
            if actor_id in self.withdrawn_github_ids:
                return True
            cutoff = self.regrant_cutoffs_by_github_id.get(actor_id)
            return self._is_before_regrant(cutoff, event_received_at)
        login_lower = _extract_login_lower(actor)
        if login_lower is not None:
            if login_lower in self.withdrawn_unpurged_logins:
                return True
            cutoff = self.regrant_cutoffs_by_login.get(login_lower)
            return self._is_before_regrant(cutoff, event_received_at)
        return False

    def is_free_text_git_name_suppressed(
        self,
        name: str | None,
        *,
        event_received_at: datetime | None = None,
    ) -> bool:
        """Return True when free-text ``commit.author.name`` matches an un-purged withdrawn member."""
        if not name:
            return False
        norm = name.lower()
        if norm in self.withdrawn_unpurged_logins:
            return True
        if norm in self.withdrawn_unpurged_display_names:
            return True
        cutoff = self.regrant_cutoffs_by_login.get(norm)
        return self._is_before_regrant(cutoff, event_received_at)

    def is_git_author_dict_suppressed(
        self,
        author_dict: Any,
        *,
        event_received_at: datetime | None = None,
    ) -> bool:
        """Check git commit author/committer dict (e.g. push webhook ``{name, email, username}``)."""
        if not isinstance(author_dict, dict):
            return False
        if _extract_int_id(author_dict) is not None:
            return self.is_actor_suppressed(
                author_dict, event_received_at=event_received_at
            )
        if self.is_actor_suppressed(author_dict, event_received_at=event_received_at):
            return True
        return self.is_free_text_git_name_suppressed(
            _extract_name_lower(author_dict),
            event_received_at=event_received_at,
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
    if display_name:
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
    member_stmt = (
        select(Member)
        .where(Member.tenant_id == tenant_id)
        .order_by(cast(Any, Member.id).asc())
        .execution_options(populate_existing=True)
    )
    if lock_members:
        member_stmt = member_stmt.with_for_update()
    members = list(session.exec(member_stmt).all())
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

    for member in members:
        history = by_member.get(member.id)
        if not history:
            continue
        active_rows = [row for row in history if row.withdrawn_at is None]
        withdrawn_rows = [row for row in history if row.withdrawn_at is not None]
        if not withdrawn_rows:
            continue
        has_real_login = bool(
            member.login and not is_withdrawn_placeholder_login(member.login)
        )
        if active_rows:
            # Explicit re-grant under ADR-013: new eligible data is allowed,
            # but queued events received strictly before the active grant's
            # ``granted_at`` must not resurrect pre-re-grant identifiers.
            grant_times = [
                ts
                for r in active_rows
                if r.granted_at is not None and (ts := _normalize_dt(r.granted_at)) is not None
            ]
            latest_grant = max(grant_times, default=None)
            if latest_grant is not None:
                regrant_ids[member.github_id] = latest_grant
                if has_real_login:
                    regrant_logins[member.login.lower()] = latest_grant
        else:
            withdrawn_ids.add(member.github_id)
            if has_real_login:
                withdrawn_logins.add(member.login.lower())
            if member.display_name:
                withdrawn_names.add(member.display_name.lower())

    return WithdrawalFilter(
        withdrawn_github_ids=frozenset(withdrawn_ids),
        withdrawn_unpurged_logins=frozenset(withdrawn_logins),
        withdrawn_unpurged_display_names=frozenset(withdrawn_names),
        regrant_cutoffs_by_github_id=regrant_ids,
        regrant_cutoffs_by_login=regrant_logins,
    )


def _scrub_git_metadata_node(node: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Remove personal ``name``/``email`` while preserving ``date``."""
    changed = False
    out = dict(node)
    for key in ("name", "email", "username", "login"):
        if key in out and out[key] is not None:
            out.pop(key, None)
            changed = True
    return out, changed


def redact_payload_for_withdrawal(
    payload: Any,
    wf: WithdrawalFilter,
    *,
    event_received_at: datetime | None = None,
) -> tuple[Any, bool]:
    """Recursively redact suppressed member identifiers from a cleaned payload.

    Returns ``(new_payload, changed)``. Preserves non-personal aggregate fields
    (timestamps, numbers, labels, states, titles, commit SHAs) and unrelated
    actors in the same payload.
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

    # Detect REST commit payloads whose top-level ``author`` / ``committer``
    # identifies a withdrawn member by numeric id so nested git ``commit.author``
    # name/email are also scrubbed while keeping ``commit.author.date``.
    scrub_nested_git_author = wf.is_actor_suppressed(
        payload.get("author"), event_received_at=event_received_at
    )
    scrub_nested_git_committer = wf.is_actor_suppressed(
        payload.get("committer"), event_received_at=event_received_at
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
                value, event_received_at=event_received_at
            ) or wf.is_git_author_dict_suppressed(
                value, event_received_at=event_received_at
            ):
                changed = True
                if "date" in value and value.get("date") is not None:
                    # Keep commit timestamp for aggregate metrics.
                    new_dict[key] = {"date": value["date"]}
                else:
                    new_dict[key] = None
            else:
                sub, sub_changed = redact_payload_for_withdrawal(
                    value, wf, event_received_at=event_received_at
                )
                if sub_changed:
                    changed = True
                new_dict[key] = sub
        elif key == "pusher" and isinstance(value, dict):
            if wf.is_git_author_dict_suppressed(
                value, event_received_at=event_received_at
            ):
                changed = True
                new_dict[key] = None
            else:
                new_dict[key] = value
        elif key == "commit" and isinstance(value, dict):
            commit_copy = dict(value)
            commit_changed = False
            for git_key, force_scrub in (
                ("author", scrub_nested_git_author),
                ("committer", scrub_nested_git_committer),
            ):
                git_val = commit_copy.get(git_key)
                if isinstance(git_val, dict) and (
                    force_scrub
                    or wf.is_git_author_dict_suppressed(
                        git_val, event_received_at=event_received_at
                    )
                ):
                    scrubbed, s_changed = _scrub_git_metadata_node(git_val)
                    if s_changed:
                        commit_copy[git_key] = scrubbed
                        commit_changed = True
            if commit_changed:
                changed = True
                new_dict[key] = commit_copy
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
