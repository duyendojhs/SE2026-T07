"""Team dashboard and progress endpoints with Redis JSON cache (#146).

Dashboard exposes team KPIs only (no per-person data, I-04):
- `prs_awaiting_review`
- `stale_issue_count`
- milestone completion percent with the `x/y issues` label (hidden when
  empty; with no milestones the payload states the reason and falls back
  to weekly throughput)
- `review_concentration_hhi`

Each KPI carries `n` and `weak_signal` (`n < 6`). Top 3 non-resolved
findings are included with their explainability fields and links.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Any, cast
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import and_
from sqlmodel import func, select

from app.api.deps import DbSession
from app.api.findings import _finding_dict, _repo_full_name
from app.api.pulse import team_today
from app.auth.dependencies import require_role, require_session, require_tenant
from app.consents.service import SCOPE_INGESTION, active_consent_conditions
from app.metrics.analytics import flow_analytics, milestone_burnup, weekly_analytics
from app.metrics.cache import (
    WeekWindow,
    dashboard_key,
    get_cached_json,
    progress_key,
    set_cached_json,
)
from app.metrics.forecast import forecast_milestone
from app.metrics.service import (
    IssueFact,
    all_milestones,
    is_bot,
    issues_closed_per_week,
    prs_awaiting_review,
    scope_change,
    team_snapshot,
    throughput_per_week,
)
from app.metrics.snapshot import build_tenant_facts
from app.models import Agreement, Consent, Finding, Member, Tenant
from app.rules.models import SEVERITY_BASE_SCORE

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["dashboard"])

NO_MILESTONE_REASON = "No milestones found; showing weekly throughput instead."
FORECAST_WEEKS = 8


def _tenant(session: DbSession, slug: str) -> Tenant:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant


def _first_review_target(session: DbSession, tenant: Tenant) -> float | None:
    """Upper limit from the team's review-time agreement that is active today."""
    today = team_today(tenant)
    agreements = session.exec(
        select(Agreement)
        .where(
            Agreement.tenant_id == tenant.id,
            Agreement.metric_key == "review_latency_hours",
            cast(Any, Agreement.comparator).in_(("<=", "<")),
            Agreement.active_from <= today,
        )
        .order_by(cast(Any, Agreement.active_from).desc())
    ).all()
    return next((a.target for a in agreements if a.active_to is None or a.active_to >= today), None)


def _empty_milestone_kpi(as_of: datetime) -> dict[str, Any]:
    return {
        "key": "milestone_completion",
        "value": None,
        "as_of": as_of.isoformat(),
        "n": 0,
        "unit": "percent",
        "weak_signal": True,
        "meta": {
            "done": 0,
            "total": 0,
            "milestone": None,
            "label": "0/0 issues",
            "percent": None,
            "hidden": True,
        },
    }


def _member_counts(session: DbSession, tenant_id: uuid.UUID) -> dict[str, int]:
    """Active human members, and how many share repository activity. Counts only."""
    rows = session.exec(
        select(Member.login, Consent.id)
        .join(
            Consent,
            and_(
                cast(Any, Consent.member_id == Member.id),
                cast(Any, Consent.tenant_id == Member.tenant_id),
                *active_consent_conditions(SCOPE_INGESTION),
            ),
            isouter=True,
        )
        .where(Member.tenant_id == tenant_id, Member.active == True)
    ).all()
    consents = [consent_id for login, consent_id in rows if not is_bot(login)]
    return {
        "active_n": len(consents),
        "activity_consent_n": sum(consent_id is not None for consent_id in consents),
    }


def _findings_by_rule(session: DbSession, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    """Open and acknowledged findings per rule, with the highest severity present."""
    rows = session.exec(
        select(Finding.rule_id, Finding.severity, func.count())
        .where(
            Finding.tenant_id == tenant_id,
            Finding.deleted_at == None,
            cast(Any, Finding.status).in_(("open", "acknowledged")),
        )
        .group_by(Finding.rule_id, Finding.severity)
    ).all()
    rules: dict[str, dict[str, Any]] = {}
    for rule_id, severity, count in rows:
        entry = rules.setdefault(rule_id, {"rule_id": rule_id, "severity": severity, "count": 0})
        entry["count"] += count
        if SEVERITY_BASE_SCORE.get(severity, 0) > SEVERITY_BASE_SCORE.get(entry["severity"], 0):
            entry["severity"] = severity
    return sorted(rules.values(), key=lambda entry: (-entry["count"], entry["rule_id"]))


def _build_dashboard(
    session: DbSession, tenant: Tenant, as_of: datetime, weeks: int
) -> dict[str, Any]:
    tenant_id = tenant.id
    facts = build_tenant_facts(session, tenant_id, as_of)
    results = {
        result.key: result
        for result in team_snapshot(facts.pr_facts, facts.issue_facts, facts.review_facts, as_of)
    }
    milestones = all_milestones(facts.issue_facts, as_of)
    milestone_kpi = milestones[0].to_dict() if milestones else _empty_milestone_kpi(as_of)
    has_milestones = bool(milestones)
    fallback: dict[str, Any] | None = None
    if not has_milestones:
        fallback = {
            "metric": throughput_per_week(facts.pr_facts, as_of).to_dict(),
            "reason": NO_MILESTONE_REASON,
        }
    awaiting = prs_awaiting_review(facts.pr_facts, facts.review_facts, as_of)
    kpis = {
        "prs_awaiting_review": awaiting.to_dict(),
        "stale_issue_count": results["stale_issue_count"].to_dict(),
        "milestone_completion": milestone_kpi,
        "review_concentration_hhi": results["review_concentration_hhi"].to_dict(),
    }
    query = (
        select(Finding)
        .where(
            Finding.tenant_id == tenant_id,
            Finding.deleted_at == None,
            Finding.status != "resolved",
        )
        .order_by(
            cast(Any, Finding.priority_score).desc(),
            cast(Any, Finding.detected_at).desc(),
        )
        .limit(3)
    )
    top_rows = session.exec(query).all()
    top_findings = [_finding_dict(row, _repo_full_name(session, row.repo_id)) for row in top_rows]
    return {
        "as_of": as_of.isoformat(),
        "kpis": kpis,
        "has_milestones": has_milestones,
        "milestone_fallback": fallback,
        "top_findings": top_findings,
        "analytics": {
            **weekly_analytics(facts.pr_facts, facts.issue_facts, facts.review_facts, as_of, weeks),
            **flow_analytics(facts.pr_facts, facts.issue_facts, facts.review_facts, as_of, weeks),
            "first_review_target_hours": _first_review_target(session, tenant),
            "findings_by_rule": _findings_by_rule(session, tenant.id),
            "members": _member_counts(session, tenant.id),
        },
    }


def _milestone_forecasts(
    issues: list[IssueFact],
    milestones: list[dict[str, Any]],
    as_of: datetime,
    team_zone: str = "Asia/Ho_Chi_Minh",
) -> list[dict[str, Any]]:
    forecasts: list[dict[str, Any]] = []
    for item in milestones:
        meta = item["meta"]
        raw_title = str(meta.get("raw_milestone") or meta["milestone"])
        repo_id = meta.get("repo_id")
        scoped = [
            i
            for i in issues
            if i.milestone_title == raw_title and (repo_id is None or i.repo_id == repo_id)
        ]
        if not scoped:
            continue
        first = min(i.created_at.replace(tzinfo=i.created_at.tzinfo or UTC) for i in scoped)
        available = max(1, math.ceil((as_of - first).total_seconds() / (7 * 86400)))
        closes = issues_closed_per_week(scoped, as_of, FORECAST_WEEKS)
        history = [int(m.value or 0) for m in closes][-min(FORECAST_WEEKS, available) :]
        due_dates = [i.milestone_due_on for i in scoped if i.milestone_due_on is not None]
        deadline: datetime | None = None
        if due_dates:
            latest_due = max(due_dates)
            deadline = datetime.combine(
                latest_due + timedelta(days=1), time.min, ZoneInfo(team_zone)
            ).astimezone(UTC)
        result = forecast_milestone(history, meta["total"] - meta["done"], as_of, deadline=deadline)
        forecasts.append(
            {
                "milestone": meta["milestone"],
                "status": result.status,
                "remaining": result.remaining,
                "weeks_of_data": result.weeks_of_data,
                "p50_weeks": result.p50_weeks,
                "p80_weeks": result.p80_weeks,
                "prob_finish_by_deadline": result.prob_finish_by_deadline,
                "median_weekly_closes": result.median_weekly_closes,
            }
        )
    return forecasts


def _build_progress(
    session: DbSession, tenant: Tenant, as_of: datetime, weeks: int
) -> dict[str, Any]:
    tenant_id = tenant.id
    facts = build_tenant_facts(session, tenant_id, as_of)
    series = weekly_analytics(facts.pr_facts, facts.issue_facts, facts.review_facts, as_of, weeks)[
        "weekly"
    ]
    milestones = [metric.to_dict() for metric in all_milestones(facts.issue_facts, as_of)]
    has_milestones = bool(milestones)
    scope = scope_change(facts.issue_facts, as_of).to_dict()
    fallback: dict[str, Any] | None = None
    if not has_milestones:
        fallback = {
            "metric": throughput_per_week(facts.pr_facts, as_of).to_dict(),
            "reason": NO_MILESTONE_REASON,
        }
    team_zone = tenant.timezone or "Asia/Ho_Chi_Minh"
    return {
        "as_of": as_of.isoformat(),
        "weeks": weeks,
        "series": series,
        "milestones": milestones,
        "milestone_forecasts": _milestone_forecasts(
            facts.issue_facts, milestones, as_of, team_zone
        ),
        "burnup": milestone_burnup(
            facts.issue_facts,
            [item["meta"] for item in milestones],
            as_of,
            weeks,
            team_zone,
        ),
        "has_milestones": has_milestones,
        "scope_change": scope,
        "throughput_fallback": fallback,
    }


@router.get("/dashboard")
def dashboard(
    session: DbSession,
    request: Request,
    slug: str,
    as_of: Annotated[datetime | None, Query()] = None,
    weeks: Annotated[WeekWindow, Query()] = WeekWindow.EIGHT,
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant = _tenant(session, slug)
    if as_of is not None:
        return _build_dashboard(session, tenant, as_of.astimezone(UTC), int(weeks))
    key = dashboard_key(tenant.id, int(weeks))
    cached = get_cached_json(key)
    if cached is not None:
        return cached
    payload = _build_dashboard(session, tenant, datetime.now(UTC), int(weeks))
    set_cached_json(key, payload)
    return payload


@router.get("/progress")
def progress(
    session: DbSession,
    request: Request,
    slug: str,
    as_of: Annotated[datetime | None, Query()] = None,
    weeks: Annotated[WeekWindow, Query()] = WeekWindow.FOUR,
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant = _tenant(session, slug)
    if as_of is not None:
        return _build_progress(session, tenant, as_of.astimezone(UTC), int(weeks))
    key = progress_key(tenant.id, int(weeks))
    cached = get_cached_json(key)
    if cached is not None:
        return cached
    payload = _build_progress(session, tenant, datetime.now(UTC), int(weeks))
    set_cached_json(key, payload)
    return payload
