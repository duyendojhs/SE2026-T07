"""Synchronous processing of one stored webhook RawEvent.

Shared by the ARQ worker job and by the webhook endpoint's inline
fallback (used when Redis/worker is unavailable, e.g. local tests),
so both paths behave identically.
"""

from __future__ import annotations

from sqlmodel import Session, select

from app.ingestion.normalizer import (
    _actor_login,
    is_pull_request_payload,
    normalize_issue,
    normalize_pull_request,
)
from app.ingestion.privacy import (
    canonical_payload_hash,
    load_withdrawal_filter,
    redact_payload_for_withdrawal,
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


def process_raw_event(
    session: Session,
    event: RawEvent,
    *,
    skip_if_processed: bool = False,
) -> str:
    """Normalize one webhook payload into metadata rows.

    Returns a short result token. Never raises for unsupported events:
    unknown types are marked processed and reported as ``ignored``.
    Lock order is strictly ``Member -> RawEvent -> activity`` so a stale
    in-memory ``RawEvent`` can never overwrite a concurrent purge.
    Caller owns commit/rollback.
    """
    event_id = event.id
    tenant_id = event.tenant_id

    # 1. Lock tenant members FIRST (matches execute_member_purge / consents)
    #    and reload current withdrawal state fresh from DB.
    wf = load_withdrawal_filter(session, tenant_id, lock_members=True)

    # 2. Lock and refresh RawEvent strictly AFTER member locks so we never
    #    read stale payload_json, received_at, repo_id, or processed_at from
    #    SQLAlchemy's identity map.
    fresh_event = session.exec(
        select(RawEvent)
        .where(RawEvent.id == event_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if fresh_event is None:
        return "not_found"
    if skip_if_processed and fresh_event.processed_at is not None:
        return "already_processed"
    event = fresh_event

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
                        closer = _actor_login(
                            sender_obj, wf, event_received_at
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
