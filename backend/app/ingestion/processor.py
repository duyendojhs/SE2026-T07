"""Synchronous processing of one stored webhook RawEvent.

Shared by the ARQ worker job and by the webhook endpoint's inline
fallback (used when Redis/worker is unavailable, e.g. local tests),
so both paths behave identically.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlmodel import Session, select

from app.ingestion.ai_signal import ai_flag_enabled
from app.ingestion.normalizer import (
    is_pull_request_payload,
    normalize_issue,
    normalize_pull_request,
)
from app.ingestion.privacy import (
    WithdrawalMarkerKeyError,
    collect_webhook_actors,
    load_withdrawal_actor_filter,
    redact_webhook_actors,
)
from app.models import Issue, PullRequest, RawEvent, Repository, utcnow


def _sender_login(payload: dict) -> str | None:
    sender = payload.get("sender")
    if isinstance(sender, dict):
        login = sender.get("login")
        return str(login) if login else None
    return None


def _upsert(
    session: Session, model: type[Issue | PullRequest], *conditions: Any, data: dict
) -> None:
    query = select(model).where(*conditions)
    if model is Issue:
        query = query.with_for_update().execution_options(populate_existing=True)
    existing = session.exec(query).first()
    if existing is None:
        if model is Issue and "title" not in data:
            return
        session.add(model(**data))
        return
    if isinstance(existing, Issue) and "title" in data and data["title"] != existing.title:
        existing.previous_title = None
        existing.title_change_sync_id = None
    for key, value in data.items():
        setattr(existing, key, value)
    session.add(existing)


def process_raw_event(session: Session, event: RawEvent) -> str:
    """Normalize one webhook payload into metadata rows.

    Returns a short result token. Never raises for unsupported events:
    unknown types are marked processed and reported as ``ignored``.
    Caller owns commit/rollback.
    """
    if event.repo_id is None:
        event.processed_at = utcnow()
        session.add(event)
        return "skipped_no_repo"
    repo = session.get(Repository, event.repo_id)
    if repo is None:
        event.processed_at = utcnow()
        session.add(event)
        return "skipped_no_repo"

    payload = event.payload_json or {}
    # Recheck fresh ingestion consent under Tenant -> Member locks so queued
    # events received before withdrawal and replays cannot restore actors.
    github_ids, has_missing_id = collect_webhook_actors(payload)
    try:
        actor_filter = load_withdrawal_actor_filter(
            session,
            event.tenant_id,
            github_ids,
            include_login_fallback=has_missing_id,
        )
    except WithdrawalMarkerKeyError:
        session.rollback()
        raise
    safe_payload = redact_webhook_actors(payload, actor_filter)
    if safe_payload is not payload:
        encoded = json.dumps(safe_payload, sort_keys=True, separators=(",", ":"), default=str)
        event.payload_json = safe_payload
        event.payload_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        payload = safe_payload
    try:
        if event.event_type == "issues":
            issue_payload = payload.get("issue") or {}
            if is_pull_request_payload(issue_payload):
                result = "pull_request_in_issues_skipped"
            else:
                data = normalize_issue(issue_payload, tenant_id=event.tenant_id, repo_id=repo.id)
                # Distinguish absent actor fields (partial updates) from
                # explicitly supplied empty lists or redacted null/empty objects.
                if "user" not in issue_payload:
                    data.pop("author_login", None)
                if "assignees" not in issue_payload:
                    data.pop("assignee_logins", None)
                action = str(payload.get("action") or "")
                if action == "closed":
                    # The webhook sender is the account that closed the issue;
                    # when present (even if redacted/empty), never fall back to
                    # closed_by or preserve an existing closer.
                    if "sender" in payload:
                        data["closed_by_login"] = _sender_login(payload)
                    elif "closed_by" not in issue_payload:
                        data.pop("closed_by_login", None)
                elif action == "reopened":
                    data["closed_by_login"] = None
                elif data.get("closed_by_login") is None and not isinstance(
                    issue_payload.get("closed_by"), dict
                ):
                    # Later events (label, edit, assign) often omit `closed_by`
                    # or send JSON null; preserve existing closer attribution,
                    # unless `closed_by` is an explicitly redacted user object.
                    data.pop("closed_by_login", None)
                if action == "milestoned":
                    data["milestone_assigned_at"] = utcnow()
                elif action == "demilestoned":
                    data["milestone_number"] = None
                    data["milestone_title"] = None
                    data["milestone_due_on"] = None
                    data["milestone_assigned_at"] = None
                _upsert(
                    session,
                    Issue,
                    Issue.repo_id == repo.id,
                    Issue.github_id == data["github_id"],
                    data=data,
                )
                result = "issue_upserted"
        elif event.event_type == "pull_request":
            pr_payload = payload.get("pull_request") or {}
            data = normalize_pull_request(
                pr_payload,
                tenant_id=event.tenant_id,
                repo_id=repo.id,
            )
            if not ai_flag_enabled(session, event.tenant_id):
                data["ai_signal"] = False
                data["ai_signal_reason"] = None
            if "user" not in pr_payload:
                data.pop("author_login", None)
            _upsert(
                session,
                PullRequest,
                PullRequest.repo_id == repo.id,
                PullRequest.github_id == data["github_id"],
                data=data,
            )
            result = "pull_request_upserted"
        else:
            result = "ignored"
    except Exception:  # noqa: BLE001 - one bad event must not crash the job
        session.rollback()
        return "error"
    event.processed_at = utcnow()
    session.add(event)
    return result
