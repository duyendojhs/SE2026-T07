"""Working agreements and intervention ledger (FR-14, FR-15, issue #66).

Agreements are team-level metric targets, versioned by active window.
Interventions record team actions; the effect endpoint compares median
cycle time before/after from stored PR metadata only. No per-person
compliance data exists in this module (ADR-009).
"""

from __future__ import annotations

import statistics
import uuid
from datetime import date, datetime, timedelta
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlmodel import select

from app.api.deps import DbSession
from app.audit.service import AuditService
from app.auth.dependencies import require_role, require_session, require_tenant
from app.metrics.cache import invalidate_dashboard_cache
from app.models import Agreement, Finding, Intervention, Member, PullRequest, Tenant
from app.rules.agreement_catalog import ENFORCED_BY, SUPPORTED_AGREEMENT_METRICS

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["coaching"])

EFFECT_WINDOW_DAYS = 21
EFFECT_MIN_N = 5
COMPARATORS = {"<=", ">=", "<", ">", "=="}


class AgreementCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    metric_key: str = Field(min_length=1, max_length=100)
    comparator: str = Field(min_length=1, max_length=20)
    target: float
    active_from: date


class InterventionCreate(BaseModel):
    action: str = Field(min_length=1, max_length=500)
    planned_at: datetime | None = None
    expected_effect: str | None = Field(default=None, max_length=500)
    finding_id: uuid.UUID | None = None
    owner_member_id: uuid.UUID | None = None


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def _member_id(session: DbSession, tenant_id: uuid.UUID, github_id: int) -> uuid.UUID | None:
    member = session.exec(
        select(Member).where(Member.tenant_id == tenant_id, Member.github_id == github_id)
    ).first()
    return member.id if member else None


def _agreement_dict(agreement: Agreement) -> dict[str, Any]:
    return {
        "id": str(agreement.id),
        "tenant_id": str(agreement.tenant_id),
        "name": agreement.name,
        "metric_key": agreement.metric_key,
        "comparator": agreement.comparator,
        "target": agreement.target,
        "active_from": agreement.active_from.isoformat(),
        "active_to": agreement.active_to.isoformat() if agreement.active_to else None,
        "created_by": str(agreement.created_by) if agreement.created_by else None,
        "enforced_by": ENFORCED_BY.get(agreement.metric_key),
    }


def _intervention_dict(intervention: Intervention) -> dict[str, Any]:
    return {
        "id": str(intervention.id),
        "tenant_id": str(intervention.tenant_id),
        "finding_id": str(intervention.finding_id) if intervention.finding_id else None,
        "action": intervention.action,
        "owner_member_id": str(intervention.owner) if intervention.owner else None,
        "planned_at": intervention.planned_at.isoformat() if intervention.planned_at else None,
        "expected_effect": intervention.expected_effect,
        "measured_at": intervention.measured_at.isoformat() if intervention.measured_at else None,
        "actual_effect": intervention.actual_effect,
        "notes": intervention.notes,
    }


@router.post("/agreements", status_code=status.HTTP_201_CREATED)
def create_agreement(
    session: DbSession, request: Request, slug: str, payload: AgreementCreate
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner")
    if payload.comparator not in COMPARATORS:
        raise HTTPException(status_code=400, detail="invalid comparator")
    tenant_id = _tenant_id(session, slug)

    previous = session.exec(
        select(Agreement).where(
            Agreement.tenant_id == tenant_id,
            Agreement.metric_key == payload.metric_key,
            Agreement.active_to == None,
        )
    ).first()
    if previous is not None:
        if payload.active_from <= previous.active_from:
            raise HTTPException(
                status_code=409, detail="new version must start after the current one"
            )
        previous.active_to = payload.active_from - timedelta(days=1)
        session.add(previous)

    agreement = Agreement(
        tenant_id=tenant_id,
        name=payload.name,
        metric_key=payload.metric_key,
        comparator=payload.comparator,
        target=payload.target,
        active_from=payload.active_from,
        created_by=_member_id(session, tenant_id, current.github_id),
    )
    session.add(agreement)
    session.flush()
    AuditService().append(
        session,
        tenant_id=tenant_id,
        actor_id=current.login,
        action="agreement.created",
        resource=f"agreement:{payload.metric_key}",
        request_payload={
            "name": payload.name,
            "metric_key": payload.metric_key,
            "comparator": payload.comparator,
            "target": payload.target,
            "active_from": payload.active_from.isoformat(),
        },
    )
    session.commit()
    session.refresh(agreement)
    # The dashboard shows the review-time target of the active agreement.
    invalidate_dashboard_cache(tenant_id)
    return _agreement_dict(agreement)


@router.get("/agreements/metrics")
def list_agreement_metrics(request: Request, slug: str) -> list[dict[str, Any]]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    return [dict(item) for item in SUPPORTED_AGREEMENT_METRICS]


@router.get("/agreements")
def list_agreements(
    session: DbSession,
    request: Request,
    slug: str,
    metric_key: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    query = select(Agreement).where(Agreement.tenant_id == tenant_id)
    if metric_key:
        query = query.where(Agreement.metric_key == metric_key)
    rows = session.exec(query.order_by(cast(Any, Agreement.active_from).desc())).all()
    return [_agreement_dict(row) for row in rows]


@router.post("/interventions", status_code=status.HTTP_201_CREATED)
def create_intervention(
    session: DbSession, request: Request, slug: str, payload: InterventionCreate
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member")
    tenant_id = _tenant_id(session, slug)
    if payload.finding_id is not None:
        finding = session.get(Finding, payload.finding_id)
        if finding is None or finding.tenant_id != tenant_id:
            raise HTTPException(status_code=400, detail="finding not found in tenant")
    if payload.owner_member_id is not None:
        owner = session.get(Member, payload.owner_member_id)
        if owner is None or owner.tenant_id != tenant_id:
            raise HTTPException(status_code=400, detail="owner member not found in tenant")

    intervention = Intervention(
        tenant_id=tenant_id,
        finding_id=payload.finding_id,
        action=payload.action,
        owner=payload.owner_member_id,
        planned_at=payload.planned_at,
        expected_effect=payload.expected_effect,
    )
    session.add(intervention)
    session.flush()
    AuditService().append(
        session,
        tenant_id=tenant_id,
        actor_id=current.login,
        action="intervention.created",
        resource=f"intervention:{intervention.id}",
        request_payload={"action": payload.action},
    )
    session.commit()
    session.refresh(intervention)
    return _intervention_dict(intervention)


@router.get("/interventions")
def list_interventions(session: DbSession, request: Request, slug: str) -> list[dict[str, Any]]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    rows = session.exec(
        select(Intervention)
        .where(Intervention.tenant_id == tenant_id)
        .order_by(cast(Any, Intervention.planned_at).desc())
    ).all()
    return [_intervention_dict(row) for row in rows]


def _median_cycle_hours(
    session: DbSession, tenant_id: uuid.UUID, lo: datetime, hi: datetime
) -> tuple[int, float | None]:
    rows = session.exec(
        select(PullRequest).where(
            PullRequest.tenant_id == tenant_id,
            cast(Any, PullRequest.merged_at).is_not(None),
            cast(Any, PullRequest.merged_at) >= lo,
            cast(Any, PullRequest.merged_at) < hi,
        )
    ).all()
    hours = sorted(
        (pr.merged_at - pr.created_at).total_seconds() / 3600.0
        for pr in rows
        if pr.merged_at is not None
    )
    if len(hours) < EFFECT_MIN_N:
        return len(hours), None
    return len(hours), float(statistics.median(hours))


@router.get("/interventions/{intervention_id}/effect")
def intervention_effect(
    session: DbSession, request: Request, slug: str, intervention_id: uuid.UUID
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    intervention = session.get(Intervention, intervention_id)
    if intervention is None or intervention.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="intervention not found")

    base = {
        "intervention_id": str(intervention.id),
        "planned_at": intervention.planned_at.isoformat() if intervention.planned_at else None,
        "window_days": EFFECT_WINDOW_DAYS,
        "min_n": EFFECT_MIN_N,
    }
    if intervention.planned_at is None:
        return {**base, "status": "not_scheduled"}

    start = intervention.planned_at
    baseline_n, baseline_median = _median_cycle_hours(
        session, tenant_id, start - timedelta(days=EFFECT_WINDOW_DAYS), start
    )
    post_n, post_median = _median_cycle_hours(
        session, tenant_id, start, start + timedelta(days=EFFECT_WINDOW_DAYS)
    )
    status_value = "insufficient_data"
    delta = None
    if baseline_median is not None and post_median is not None:
        status_value = "measured"
        delta = post_median - baseline_median
    return {
        **base,
        "status": status_value,
        "baseline": {"n": baseline_n, "median_cycle_hours": baseline_median},
        "post": {"n": post_n, "median_cycle_hours": post_median},
        "delta_median_hours": delta,
    }
