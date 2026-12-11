"""Self-declared AI-signal derivation and the ADR-013 consent gate.

Signals are derived transiently from payload fields already in hand
(branch ref, author type, commit message trailers). Trailer text itself
is never returned or stored — only the boolean/enum result.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlmodel import Session, select

from app.models import Consent, Member

AI_BRANCH_PREFIXES = ("copilot/", "claude/", "codex/", "cursor/", "chatgpt/")
AI_CONSENT_SCOPE = "ai_signal"
CONSENT_VERSION = 1


def derive_commit_ai_coauthored(payload: dict[str, Any]) -> bool:
    """True when the commit message carries a Co-authored-by trailer."""
    message = str((payload.get("commit") or {}).get("message") or "")
    return any(
        line.strip().lower().startswith("co-authored-by:")
        for line in message.splitlines()
    )


def derive_pr_ai_signal(payload: dict[str, Any]) -> tuple[bool, str | None]:
    """Derive (signal, reason) from a pull-request payload.

    Reasons: ``bot`` (author is a bot account), ``branch_prefix``
    (head branch names a known AI coding tool). Trailer-based signals
    are applied later from commits (see backfill).
    """
    user = payload.get("user") or {}
    login = str(user.get("login") or "")
    if user.get("type") == "Bot" or login.endswith("[bot]"):
        return True, "bot"
    head_ref = str((payload.get("head") or {}).get("ref") or "")
    if head_ref.startswith(AI_BRANCH_PREFIXES):
        return True, "branch_prefix"
    return False, None


def ai_flag_enabled(session: Session, tenant_id: uuid.UUID) -> bool:
    """ADR-013 gate: the AI flag is on only when every active member of the
    tenant holds a current, non-withdrawn (c) `ai_signal` consent."""
    members = session.exec(
        select(Member).where(Member.tenant_id == tenant_id, Member.active == True)
    ).all()
    if not members:
        return False
    for member in members:
        consent = session.exec(
            select(Consent).where(
                Consent.member_id == member.id,
                Consent.scope_item == AI_CONSENT_SCOPE,
                Consent.consent_version == CONSENT_VERSION,
                Consent.withdrawn_at == None,
            )
        ).first()
        if consent is None:
            return False
    return True
