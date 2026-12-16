"""Synchronous processing of one stored webhook RawEvent.

Shared by the ARQ worker job and by the webhook endpoint's inline
fallback (used when Redis/worker is unavailable, e.g. local tests),
so both paths behave identically.
"""

from __future__ import annotations

from sqlmodel import Session, select

from app.ingestion.normalizer import (
    is_pull_request_payload,
    normalize_issue,
    normalize_pull_request,
)
from app.models import Issue, PullRequest, RawEvent, Repository, utcnow


def _upsert(session: Session, model: type, *conditions: object, data: dict) -> None:
    existing = session.exec(select(model).where(*conditions)).first()  # type: ignore[arg-type]
    if existing is None:
        session.add(model(**data))
        return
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
    try:
        if event.event_type == "issues":
            issue_payload = payload.get("issue") or {}
            if is_pull_request_payload(issue_payload):
                result = "pull_request_in_issues_skipped"
            else:
                data = normalize_issue(
                    issue_payload, tenant_id=event.tenant_id, repo_id=repo.id
                )
                action = str(payload.get("action") or "")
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
            data = normalize_pull_request(
                payload.get("pull_request") or {},
                tenant_id=event.tenant_id,
                repo_id=repo.id,
            )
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
