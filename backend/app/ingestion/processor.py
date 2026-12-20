"""Synchronous processing of one stored webhook RawEvent.

Shared by the ARQ worker job and by the webhook endpoint's inline
fallback (used when Redis/worker is unavailable, e.g. local tests),
so both paths behave identically.
"""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Session, select

from app.ingestion.normalizer import (
    is_pull_request_payload,
    normalize_issue,
    normalize_pull_request,
)
from app.ingestion.privacy import (
    WithdrawalFilter,
    canonical_payload_hash,
    load_withdrawal_filter,
    redact_payload_for_withdrawal,
)
from app.models import Issue, PullRequest, RawEvent, Repository, utcnow


def _sender_login(
    payload: dict,
    withdrawal_filter: WithdrawalFilter | None = None,
    event_received_at: datetime | None = None,
) -> str | None:
    sender = payload.get("sender")
    if isinstance(sender, dict):
        if (
            withdrawal_filter is not None
            and withdrawal_filter.is_actor_suppressed(
                sender, event_received_at=event_received_at
            )
        ):
            return None
        login = sender.get("login")
        return str(login) if login else None
    return None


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

    raw_payload = event.payload_json or {}
    # Lock tenant members FIRST (matches execute_member_purge / consents lock
    # order) and recheck current withdrawal state before writing any rows.
    wf = load_withdrawal_filter(session, event.tenant_id, lock_members=True)
    event_received_at = event.received_at
    if not wf.is_empty and raw_payload:
        redacted, raw_changed = redact_payload_for_withdrawal(
            raw_payload, wf, event_received_at=event_received_at
        )
        if raw_changed:
            event.payload_json = redacted
            event.payload_hash = canonical_payload_hash(redacted)
            payload = redacted
        else:
            payload = raw_payload
    else:
        payload = raw_payload

    try:
        if event.event_type == "issues":
            issue_payload = payload.get("issue") or {}
            if is_pull_request_payload(issue_payload):
                result = "pull_request_in_issues_skipped"
            else:
                data = normalize_issue(
                    issue_payload,
                    tenant_id=event.tenant_id,
                    repo_id=repo.id,
                    withdrawal_filter=wf,
                    event_received_at=event_received_at,
                )
                action = str(payload.get("action") or "")
                sender_obj = raw_payload.get("sender")
                sender_suppressed = wf.is_actor_suppressed(
                    sender_obj, event_received_at=event_received_at
                )
                raw_closed_by = (raw_payload.get("issue") or {}).get("closed_by")
                closed_by_suppressed = wf.is_actor_suppressed(
                    raw_closed_by, event_received_at=event_received_at
                )
                if action == "closed":
                    if sender_suppressed:
                        data["closed_by_login"] = None
                    else:
                        closer = _sender_login(
                            payload, wf, event_received_at
                        ) or data.get("closed_by_login")
                        if closer:
                            data["closed_by_login"] = closer
                        elif closed_by_suppressed:
                            data["closed_by_login"] = None
                        else:
                            data.pop("closed_by_login", None)
                elif action == "reopened":
                    data["closed_by_login"] = None
                elif data.get("closed_by_login") is None:
                    if closed_by_suppressed:
                        data["closed_by_login"] = None
                    else:
                        # Later events (label, edit, assign) often omit `closed_by`;
                        # never wipe an attribution already recorded.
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
            data = normalize_pull_request(
                payload.get("pull_request") or {},
                tenant_id=event.tenant_id,
                repo_id=repo.id,
                withdrawal_filter=wf,
                event_received_at=event_received_at,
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
