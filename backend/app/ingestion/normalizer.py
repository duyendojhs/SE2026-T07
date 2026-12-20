"""Turn allowlisted GitHub payloads into metadata-only row dictionaries."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from app.github.allowed_endpoints import comment_metadata, commit_subject
from app.ingestion.ai_signal import derive_commit_ai_coauthored, derive_pr_ai_signal
from app.ingestion.privacy import WithdrawalFilter


def parse_timestamp(value: Any, *, fallback: datetime | None = None) -> datetime:
    """Parse GitHub ISO timestamps and normalise to UTC."""

    if not value:
        return fallback or datetime.now(UTC)
    text = str(value).replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    return parse_timestamp(value).date()


def is_pull_request_payload(payload: dict[str, Any]) -> bool:
    """GitHub marks PRs inside the issues endpoint with a `pull_request` key.

    Key presence is the signal (not truthiness): the value may be an empty
    dict in stripped fixtures.
    """
    return "pull_request" in payload


def _login(value: Any) -> str | None:
    if isinstance(value, dict):
        login = value.get("login")
        return str(login) if login else None
    return None


def normalize_repository(
    payload: dict[str, Any], *, tenant_id: uuid.UUID, installation_id: uuid.UUID | None
) -> dict[str, Any]:
    return {
        "tenant_id": tenant_id,
        "installation_id": installation_id,
        "github_id": int(payload["id"]),
        "full_name": str(payload["full_name"]),
        "default_branch": str(payload.get("default_branch") or "main"),
        "private": bool(payload.get("private")),
    }


def _actor_login(
    value: Any,
    withdrawal_filter: WithdrawalFilter | None = None,
    event_received_at: datetime | None = None,
) -> str | None:
    if (
        withdrawal_filter is not None
        and withdrawal_filter.is_actor_suppressed(
            value, event_received_at=event_received_at
        )
    ):
        return None
    return _login(value)


def normalize_issue(
    payload: dict[str, Any],
    *,
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    withdrawal_filter: WithdrawalFilter | None = None,
    event_received_at: datetime | None = None,
) -> dict[str, Any]:
    if is_pull_request_payload(payload):
        raise ValueError("pull request payload must use normalize_pull_request, not normalize_issue")
    milestone_raw = payload.get("milestone")
    milestone: dict[str, Any] = milestone_raw if isinstance(milestone_raw, dict) else {}
    milestone_number_raw = milestone.get("number")
    milestone_number = (
        int(milestone_number_raw) if milestone_number_raw is not None else None
    )
    milestone_title = (
        str(milestone["title"])[:300] if milestone.get("title") else None
    )
    has_milestone = milestone_number is not None or milestone_title is not None
    return {
        "tenant_id": tenant_id,
        "repo_id": repo_id,
        "github_id": int(payload["id"]),
        "number": int(payload["number"]),
        "title": str(payload.get("title") or "")[:500],
        "state": str(payload.get("state") or "open")[:20],
        "author_login": _actor_login(
            payload.get("user"), withdrawal_filter, event_received_at
        ),
        "assignee_logins": [
            login
            for item in payload.get("assignees") or []
            if (
                login := _actor_login(item, withdrawal_filter, event_received_at)
            )
            is not None
        ],
        "labels": [
            str(item.get("name"))
            for item in payload.get("labels") or []
            if isinstance(item, dict) and item.get("name")
        ],
        "created_at": parse_timestamp(payload.get("created_at")),
        "updated_at": parse_timestamp(payload.get("updated_at")),
        "closed_at": (
            parse_timestamp(payload["closed_at"]) if payload.get("closed_at") else None
        ),
        "closed_by_login": _actor_login(
            payload.get("closed_by"), withdrawal_filter, event_received_at
        ),
        "milestone_number": milestone_number,
        "milestone_title": milestone_title,
        "milestone_due_on": (
            _parse_date(milestone.get("due_on")) if has_milestone else None
        ),
    }


def normalize_pull_request(
    payload: dict[str, Any],
    *,
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    withdrawal_filter: WithdrawalFilter | None = None,
    event_received_at: datetime | None = None,
) -> dict[str, Any]:
    merged_at = parse_timestamp(payload["merged_at"]) if payload.get("merged_at") else None
    state = "merged" if merged_at else str(payload.get("state") or "open")
    base = payload.get("base") or {}
    head = payload.get("head") or {}
    ai_signal, ai_signal_reason = derive_pr_ai_signal(payload)
    return {
        "tenant_id": tenant_id,
        "repo_id": repo_id,
        "github_id": int(payload["id"]),
        "number": int(payload["number"]),
        "title": str(payload.get("title") or "")[:500],
        "state": state[:20],
        "author_login": _actor_login(
            payload.get("user"), withdrawal_filter, event_received_at
        ),
        "created_at": parse_timestamp(payload.get("created_at")),
        "updated_at": parse_timestamp(payload.get("updated_at")),
        "merged_at": merged_at,
        "closed_at": (
            parse_timestamp(payload["closed_at"]) if payload.get("closed_at") else None
        ),
        "is_draft": bool(payload.get("draft")),
        "additions": int(payload.get("additions") or 0),
        "deletions": int(payload.get("deletions") or 0),
        "changed_files": int(payload.get("changed_files") or 0),
        "base_branch": str(base.get("ref")) if base.get("ref") else None,
        "head_sha": str(head.get("sha")) if head.get("sha") else None,
        "merge_commit_sha": (
            str(payload["merge_commit_sha"]) if payload.get("merge_commit_sha") else None
        ),
        "ai_signal": ai_signal,
        "ai_signal_reason": ai_signal_reason,
    }


def normalize_review(
    payload: dict[str, Any],
    *,
    tenant_id: uuid.UUID,
    pr_id: uuid.UUID,
    withdrawal_filter: WithdrawalFilter | None = None,
    event_received_at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "tenant_id": tenant_id,
        "pr_id": pr_id,
        "github_id": int(payload["id"]),
        "reviewer_login": _actor_login(
            payload.get("user"), withdrawal_filter, event_received_at
        ),
        "state": str(payload.get("state") or "UNKNOWN")[:50],
        "submitted_at": (
            parse_timestamp(payload["submitted_at"])
            if payload.get("submitted_at")
            else None
        ),
    }


def normalize_comment(
    payload: dict[str, Any],
    *,
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    parent_type: str,
    parent_id: int,
    withdrawal_filter: WithdrawalFilter | None = None,
    event_received_at: datetime | None = None,
) -> dict[str, Any]:
    body_length, has_code_block = comment_metadata(payload)
    return {
        "tenant_id": tenant_id,
        "repo_id": repo_id,
        "github_id": int(payload["id"]),
        "parent_type": parent_type[:20],
        "parent_id": parent_id,
        "author_login": _actor_login(
            payload.get("user"), withdrawal_filter, event_received_at
        ),
        "created_at": parse_timestamp(payload.get("created_at")),
        "updated_at": parse_timestamp(payload.get("updated_at")),
        "body_length": body_length,
        "has_code_block": has_code_block,
    }


def normalize_commit(
    payload: dict[str, Any],
    *,
    tenant_id: uuid.UUID,
    repo_id: uuid.UUID,
    withdrawal_filter: WithdrawalFilter | None = None,
    event_received_at: datetime | None = None,
) -> dict[str, Any]:
    commit = payload.get("commit") or {}
    author = payload.get("author") or {}
    commit_author = commit.get("author") or {}
    author_suppressed = (
        withdrawal_filter is not None
        and withdrawal_filter.is_actor_suppressed(
            author, event_received_at=event_received_at
        )
    )
    if author_suppressed:
        # Never fall back to free-text git author name when the platform
        # author identity matches a withdrawn member.
        resolved_author: str | None = None
    else:
        resolved_author = _login(author)
        if resolved_author is None:
            raw_name = commit_author.get("name")
            name_str = str(raw_name) if raw_name else None
            if (
                name_str
                and withdrawal_filter is not None
                and withdrawal_filter.is_free_text_git_name_suppressed(
                    name_str, event_received_at=event_received_at
                )
            ):
                resolved_author = None
            else:
                resolved_author = name_str
    return {
        "tenant_id": tenant_id,
        "repo_id": repo_id,
        "sha": str(payload["sha"])[:64],
        "author_login": resolved_author,
        "committed_at": parse_timestamp(
            commit_author.get("date") or payload.get("created_at")
        ),
        "message_subject": commit_subject(payload),
        "ai_coauthored": derive_commit_ai_coauthored(payload),
    }
