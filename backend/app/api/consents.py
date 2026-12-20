"""Consent API: per-member opt-in and withdrawal with real effects (#145).

- ``GET  /api/v1/tenants/{slug}/me/consents``
- ``POST /api/v1/tenants/{slug}/me/consents`` body ``{"scope": "..."}``
  (explicit opt-in only; a new member has nothing granted)
- ``POST /api/v1/tenants/{slug}/me/consents/{scope}/withdraw``

Scopes accept canonical names and brief item aliases (a/b/c).
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlmodel import Session, select

from app.api.deps import DbSession
from app.audit.service import AuditService
from app.auth.dependencies import require_role, require_session, require_tenant
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_AI_SIGNAL,
    SCOPE_INGESTION,
    alias_for,
    clear_tenant_ai_signals,
    consent_state,
    grant_consent,
    member_consents,
    resolve_scope,
    withdraw_consent,
)
from app.ingestion.privacy import WithdrawalMarkerKeyError
from app.ingestion.queue import (
    PurgeJobTerminalError,
    enqueue_member_purge,
)
from app.ingestion.retention import execute_member_purge
from app.metrics.cache import invalidate_dashboard_cache
from app.models import Consent, Member, Tenant
from app.rules.runner import execute_rules

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["consents"])
logger = logging.getLogger(__name__)


def _resolve_terminal_complete_purge_status(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    member_id: uuid.UUID,
    consent_id: uuid.UUID,
) -> tuple[str, bool]:
    """Re-read DB state when ARQ holds a completed (success=True) job result.

    Returns ``(purge_status, is_unavailable)``. Never claims ``scheduled``.
    """
    row = session.exec(
        select(Consent)
        .where(
            Consent.id == consent_id,
            Consent.tenant_id == tenant_id,
            Consent.member_id == member_id,
        )
        .execution_options(populate_existing=True)
    ).first()
    if row is not None and row.purged_at is not None:
        return "already_purged", False
    active_grant = session.exec(
        select(Consent.id)
        .where(
            Consent.tenant_id == tenant_id,
            Consent.member_id == member_id,
            Consent.scope_item == SCOPE_INGESTION,
            Consent.consent_version == CONSENT_VERSION,
            Consent.withdrawn_at == None,
        )
        .execution_options(populate_existing=True)
    ).first()
    if active_grant is not None:
        return "skipped_regranted", False
    if row is not None and row.legacy_unreconciled:
        return "skipped_ambiguous_legacy", False
    return "pending_unavailable", True


class ConsentRequest(BaseModel):
    scope: str


def _tenant_id(session: Session, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def _member(session: Session, tenant_id: uuid.UUID, github_id: int) -> Member:
    member = session.exec(
        select(Member).where(
            Member.tenant_id == tenant_id, Member.github_id == github_id
        )
    ).first()
    if member is None:
        raise HTTPException(status_code=404, detail="member not found")
    return member


def _resolve_or_422(scope: str) -> str:
    try:
        return resolve_scope(scope)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _latest_withdrawn_ingestion_rows(
    session: Session, tenant_id: uuid.UUID, member_id: uuid.UUID
) -> list[Consent]:
    return list(
        session.exec(
            select(Consent)
            .where(
                Consent.tenant_id == tenant_id,
                Consent.member_id == member_id,
                Consent.scope_item == SCOPE_INGESTION,
                Consent.consent_version == CONSENT_VERSION,
                Consent.withdrawn_at != None,
            )
            .order_by(cast(Any, Consent.withdrawn_at).desc())
            .execution_options(populate_existing=True)
        ).all()
    )


def _map_purge_status(purge_status: str) -> str:
    if purge_status == "purged":
        return "completed"
    if purge_status == "skipped_already_purged":
        return "already_purged"
    return purge_status


@router.get("/me/consents")
def get_my_consents(session: DbSession, request: Request, slug: str) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    member = _member(session, tenant_id, current.github_id)
    return member_consents(session, member)


@router.post("/me/consents")
def grant_my_consent(
    session: DbSession, request: Request, slug: str, payload: ConsentRequest
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member")
    tenant_id = _tenant_id(session, slug)
    member = _member(session, tenant_id, current.github_id)
    scope = _resolve_or_422(payload.scope)
    _consent, created = grant_consent(session, tenant_id, member.id, scope)
    if created:
        AuditService().append(
            session,
            tenant_id=tenant_id,
            actor_id=f"member:{member.id}",
            action="consent.granted",
            resource=f"consent:{scope}",
            request_payload={"scope": scope, "version": CONSENT_VERSION},
        )
    session.commit()
    invalidate_dashboard_cache(tenant_id)
    state = consent_state(session, member, scope)
    state["changed"] = created
    return state


@router.post("/me/consents/{scope}/withdraw")
async def withdraw_my_consent(
    session: DbSession, request: Request, slug: str, scope: str
) -> Any:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member")
    tenant_id = _tenant_id(session, slug)
    member = _member(session, tenant_id, current.github_id)
    canonical = _resolve_or_422(scope)
    member_id = member.id
    consent, changed = withdraw_consent(session, tenant_id, member_id, canonical)
    if changed and consent is not None:
        AuditService().append(
            session,
            tenant_id=tenant_id,
            actor_id=f"member:{member_id}",
            action="consent.withdrawn",
            resource=f"consent:{canonical}",
            request_payload={"scope": canonical, "version": CONSENT_VERSION},
        )
    session.commit()
    response: dict[str, Any] = {
        "scope": canonical,
        "alias": alias_for(canonical),
        "version": CONSENT_VERSION,
        "granted": False,
        "changed": changed,
        "withdrawn_at": (
            consent.withdrawn_at.isoformat()
            if consent is not None and consent.withdrawn_at is not None
            else None
        ),
    }
    try:
        if changed and canonical == SCOPE_AI_SIGNAL:
            # Scope (c): workspace AI flag goes off (consent gate is live),
            # stored signals are cleared and rules rerun without annotations.
            cleared = clear_tenant_ai_signals(session, tenant_id)
            session.commit()
            _result, error = execute_rules(session, tenant_id)
            response["ai_signals_cleared"] = cleared
            response["rules_error"] = error
        elif canonical == SCOPE_INGESTION:
            target_consent: Consent | None = consent if changed else None
            if target_consent is None:
                withdrawn_rows = _latest_withdrawn_ingestion_rows(
                    session, tenant_id, member_id
                )
                if withdrawn_rows and withdrawn_rows[0].withdrawn_at is not None:
                    response["withdrawn_at"] = withdrawn_rows[0].withdrawn_at.isoformat()
                pending_ordinary = next(
                    (
                        r
                        for r in withdrawn_rows
                        if r.purged_at is None and not r.legacy_unreconciled
                    ),
                    None,
                )
                if pending_ordinary is not None:
                    target_consent = pending_ordinary
                elif withdrawn_rows:
                    if all(
                        r.purged_at is None and r.legacy_unreconciled
                        for r in withdrawn_rows
                    ):
                        response["purge"] = "skipped_ambiguous_legacy"
                    elif any(r.purged_at is not None for r in withdrawn_rows):
                        response["purge"] = "already_purged"
            if target_consent is not None:
                # Scope (a): purge now via the worker, with the retention sweep
                # as the 24h backstop. Without Redis, purge inline so nothing waits.
                try:
                    scheduled = await enqueue_member_purge(
                        str(tenant_id),
                        str(member_id),
                        str(target_consent.id),
                    )
                except PurgeJobTerminalError as exc:
                    if exc.status == "terminal_failed":
                        response["purge"] = "pending_unavailable"
                        response["retryable"] = True
                        response["detail"] = (
                            "withdrawal recorded; prior purge job exhausted retries "
                            "and requires recovery"
                        )
                        return JSONResponse(status_code=503, content=response)
                    resolved_status, is_unavail = (
                        _resolve_terminal_complete_purge_status(
                            session,
                            tenant_id=tenant_id,
                            member_id=member_id,
                            consent_id=target_consent.id,
                        )
                    )
                    response["purge"] = resolved_status
                    if is_unavail:
                        response["retryable"] = True
                        response["detail"] = (
                            "withdrawal recorded; prior purge job completed "
                            "without purging pending obligation"
                        )
                        return JSONResponse(status_code=503, content=response)
                else:
                    if scheduled:
                        response["purge"] = "scheduled"
                    else:
                        try:
                            purge_status, _counts = execute_member_purge(
                                session,
                                tenant_id=tenant_id,
                                member_id=member_id,
                                expected_withdrawn_consent_id=target_consent.id,
                                require_withdrawn_ingestion=True,
                                allow_multiple_pending=True,
                            )
                        except WithdrawalMarkerKeyError:
                            logger.error(
                                "inline member purge unavailable due to invalid or missing withdrawal marker key configuration"
                            )
                            response["purge"] = "pending_unavailable"
                            response["retryable"] = True
                            response["detail"] = (
                                "withdrawal recorded; purge pending due to unavailable "
                                "withdrawal marker key configuration"
                            )
                            return JSONResponse(status_code=503, content=response)
                        response["purge"] = _map_purge_status(purge_status)
    finally:
        invalidate_dashboard_cache(tenant_id)
    return response
