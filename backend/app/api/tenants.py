"""Tenant-scoped repository, sync, and audit endpoints."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import update
from sqlmodel import select

from app.api.deps import DbSession
from app.audit.service import AuditService
from app.auth.dependencies import require_role, require_session, require_tenant
from app.core.config import settings
from app.github.app_auth import GitHubAPIError, GitHubAppAuth, GitHubAppNotConfigured
from app.github.client import GitHubClient
from app.ingestion.backfill import BackfillService
from app.ingestion.sync_lock import (
    SyncOwnershipLostError,
    recover_stale_sync_if_needed,
    try_acquire_sync_ownership,
)
from app.models import AuditLog, Installation, Issue, Repository

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["tenants"])


def build_github_client(installation_id: int) -> GitHubClient:
    app_auth = GitHubAppAuth()
    if not app_auth.configured:
        app_auth.close()
        raise GitHubAppNotConfigured("GitHub App is not configured")
    token = app_auth.installation_token(installation_id)
    app_auth.close()
    return GitHubClient(token_provider=lambda: token)


@router.get("/repos")
def list_repos(session: DbSession, request: Request, slug: str) -> list[dict[str, Any]]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    repos = session.exec(
        select(Repository).where(Repository.tenant_id == _tenant_id(session, slug))
    ).all()
    return [
        {
            "id": str(repo.id),
            "github_id": repo.github_id,
            "full_name": repo.full_name,
            "default_branch": repo.default_branch,
            "private": repo.private,
            "sync_status": repo.sync_status,
            "last_synced_at": repo.last_synced_at,
        }
        for repo in repos
    ]


@router.post("/repos/{repo_id}/sync")
def sync_repo(
    session: DbSession,
    request: Request,
    slug: str,
    repo_id: uuid.UUID,
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member")
    repo = session.exec(
        select(Repository).where(
            Repository.id == repo_id,
            Repository.tenant_id == _tenant_id(session, slug),
        )
    ).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    now = datetime.now(UTC)
    if repo.sync_status == "syncing":
        liveness = repo.sync_heartbeat_at or repo.sync_started_at
        if liveness is not None:
            liveness = liveness.replace(tzinfo=UTC) if liveness.tzinfo is None else liveness
            elapsed = (now - liveness).total_seconds()
            if elapsed < settings.sync_stale_timeout_seconds:
                raise HTTPException(status_code=409, detail="sync already in progress")
        # Stale or unrecorded syncing state: atomically reset before downstream
        # validation (e.g., missing installation) so an abandoned run cannot wedge the repo.
        if repo.installation_id is None:
            recover_stale_sync_if_needed(
                session,
                tenant_id=repo.tenant_id,
                repo_id=repo.id,
                stale_timeout_seconds=settings.sync_stale_timeout_seconds,
                now=now,
            )
            session.refresh(repo)
    if settings.sync_cooldown_seconds > 0 and repo.last_synced_at is not None:
        last = repo.last_synced_at
        last = last.replace(tzinfo=UTC) if last.tzinfo is None else last
        remaining = settings.sync_cooldown_seconds - (now - last).total_seconds()
        if remaining > 0:
            raise HTTPException(
                status_code=429,
                detail="sync cooldown active",
                headers={"Retry-After": str(math.ceil(remaining))},
            )
    if repo.installation_id is None:
        raise HTTPException(status_code=400, detail="repository has no installation")
    installation = session.get(Installation, repo.installation_id)
    if installation is None:
        raise HTTPException(status_code=400, detail="installation not found")
    try:
        client = build_github_client(installation.installation_id)
    except GitHubAppNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GitHubAPIError as exc:
        raise HTTPException(status_code=502, detail="GitHub client authentication failed") from exc
    owner_token = try_acquire_sync_ownership(
        session,
        tenant_id=repo.tenant_id,
        repo_id=repo.id,
        stale_timeout_seconds=settings.sync_stale_timeout_seconds,
        now=now,
    )
    if owner_token is None:
        client.close()
        raise HTTPException(status_code=409, detail="sync already in progress")
    session.refresh(repo)
    try:
        result = BackfillService(
            session,
            client,
            tenant_id=repo.tenant_id,
            repo=repo,
            audit=AuditService(),
            owner_token=owner_token,
        ).run()
    except SyncOwnershipLostError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        client.close()
    return {
        "status": result.status,
        "counts": result.counts,
        "errors": result.errors,
        "backfill_days": settings.backfill_days,
        "issue_title_undo_handles": result.issue_title_undo_handles,
    }


@router.post("/repos/{repo_id}/issues/{issue_id}/title/undo")
def undo_issue_title(
    session: DbSession,
    request: Request,
    slug: str,
    repo_id: uuid.UUID,
    issue_id: uuid.UUID,
    sync_id: uuid.UUID,
) -> dict[str, Any]:
    """Restore the latest local sync snapshot without writing to GitHub."""
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member")
    tenant_id = _tenant_id(session, slug)
    columns = cast(Any, Issue).__table__.c
    scope = (
        columns.id == issue_id,
        columns.repo_id == repo_id,
        columns.tenant_id == tenant_id,
        select(Repository)
        .where(Repository.id == repo_id, Repository.tenant_id == tenant_id)
        .exists(),
    )
    try:
        # Claim the snapshot in the write itself. Only the winner appends an audit entry.
        number = session.execute(
            update(Issue)
            .where(
                *scope, columns.title_change_sync_id == sync_id, columns.previous_title.is_not(None)
            )
            .values(title=columns.previous_title, previous_title=None)
            .returning(columns.number)
            .execution_options(synchronize_session=False)
        ).scalar_one_or_none()
        if number is None:
            issue = session.exec(select(Issue).where(*scope)).first()
            if issue is None:
                raise HTTPException(status_code=404, detail="issue not found")
            if issue.title_change_sync_id != sync_id or issue.previous_title is not None:
                raise HTTPException(status_code=409, detail="undo handle is stale")
            return {
                "status": "already_undone",
                "issue_id": str(issue_id),
                "issue_number": issue.number,
            }

        AuditService().append(
            session,
            tenant_id=tenant_id,
            actor_id=f"github:{current.github_id}",
            action="issue.title.undo",
            resource=f"repos/{repo_id}/issues/{issue_id}/title",
            request_payload={"issue_id": str(issue_id), "sync_id": str(sync_id)},
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {"status": "undone", "issue_id": str(issue_id), "issue_number": number}


@router.get("/audit")
def audit_log(
    session: DbSession, request: Request, slug: str, limit: int = 100
) -> list[dict[str, Any]]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    entries = session.exec(
        select(AuditLog)
        .where(AuditLog.tenant_id == tenant_id)
        .order_by(cast(Any, AuditLog.seq).desc())
        .limit(min(max(limit, 1), 500))
    ).all()
    return [
        {
            "id": str(entry.id),
            "actor_hash": entry.actor_hash,
            "action": entry.action,
            "resource": entry.resource,
            "request_hash": entry.request_hash,
            "seq": entry.seq,
            "prev_hash": entry.prev_hash,
            "entry_hash": entry.entry_hash,
            "created_at": entry.created_at,
        }
        for entry in entries
    ]


@router.get("/audit/verify")
def verify_audit(session: DbSession, request: Request, slug: str) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    return AuditService().verify(session, tenant_id=_tenant_id(session, slug))


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    from app.models import Tenant

    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id
