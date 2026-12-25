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
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlmodel import Session, select

from app.api.deps import DbSession
from app.audit.service import AuditService
from app.auth.dependencies import require_role, require_session, require_tenant
from app.consents.service import (
    CONSENT_VERSION,
    SCOPE_AI_SIGNAL,
    SCOPE_INGESTION,
    SCOPE_PULSE,
    alias_for,
    clear_tenant_ai_signals,
    consent_state,
    grant_consent,
    member_consents,
    resolve_scope,
    withdraw_consent,
)
from app.ingestion.privacy import WithdrawalMarkerKeyError
from app.ingestion.queue import PurgeJobTerminalError, enqueue_member_purge
from app.ingestion.retention import (
    execute_member_purge,
    purge_member_pulse_responses,
)
from app.metrics.cache import invalidate_dashboard_cache
from app.models import Member, Tenant
from app.rules.runner import execute_rules
from app.worker import resolve_terminal_purge_status

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["consents"])
logger = logging.getLogger(__name__)


class ConsentRequest(BaseModel):
    scope: str


def _tenant_id(session: Session, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def _member(session: Session, tenant_id: uuid.UUID, github_id: int) -> Member:
    member = session.exec(
        select(Member).where(Member.tenant_id == tenant_id, Member.github_id == github_id)
    ).first()
    if member is None:
        raise HTTPException(status_code=404, detail="member not found")
    return member


def _resolve_or_422(scope: str) -> str:
    try:
        return resolve_scope(scope)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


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
) -> dict[str, Any]:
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
    if changed and canonical == SCOPE_AI_SIGNAL:
        # Scope (c): workspace AI flag goes off (consent gate is live),
        # stored signals are cleared and rules rerun without annotations.
        cleared = clear_tenant_ai_signals(session, tenant_id)
        session.commit()
        _result, error = execute_rules(session, tenant_id)
        response["ai_signals_cleared"] = cleared
        if error is not None:
            logger.warning("rules rerun failed after ai_signal consent withdrawal")
            response["rules_error"] = "rules_rerun_failed"
        else:
            response["rules_error"] = None
    elif changed and canonical == SCOPE_PULSE:
        # Scope (d): remove this member's pulse rows inline by recomputed
        # keys. Aggregates recompute and may drop below the floor; re-grant
        # does not backfill answers.
        deleted = purge_member_pulse_responses(session, tenant_id=tenant_id, member_id=member_id)
        session.commit()
        response["pulse_rows_deleted"] = deleted
    elif changed and consent is not None and canonical == SCOPE_INGESTION:
        # Scope (a): purge now via the worker, with the retention sweep as
        # the 24h backstop. Without Redis, purge inline so nothing waits.
        # Preserves HTTP 200 contract and never uses repeated POST withdraw as retry.
        try:
            scheduled = await enqueue_member_purge(str(tenant_id), str(member_id), str(consent.id))
        except PurgeJobTerminalError as exc:
            if exc.status == "terminal_failed":
                response["purge"] = "pending_unavailable"
            else:
                response["purge"] = resolve_terminal_purge_status(
                    session,
                    tenant_id=tenant_id,
                    member_id=member_id,
                    consent_id=consent.id,
                )
        else:
            if scheduled:
                response["purge"] = "scheduled"
            else:
                try:
                    purge_status, _counts = execute_member_purge(
                        session,
                        tenant_id=tenant_id,
                        member_id=member_id,
                        expected_withdrawn_consent_id=consent.id,
                        require_withdrawn_ingestion=True,
                        allow_multiple_pending=True,
                    )
                except WithdrawalMarkerKeyError:
                    logger.error(
                        "inline member purge pending due to unavailable withdrawal marker key configuration"
                    )
                    response["purge"] = "pending_unavailable"
                else:
                    response["purge"] = (
                        "completed"
                        if purge_status == "purged"
                        else "already_purged"
                        if purge_status == "skipped_already_purged"
                        else purge_status
                    )
    invalidate_dashboard_cache(tenant_id)
    return response
