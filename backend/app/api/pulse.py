"""Weekly pulse: pseudonymous submissions, suppressed aggregates, Perception Gap.

Model (ADR-011): one row per member per week with three 1-5 answers.
Identity never persists: only HMAC respondent keys are stored, never
returned by any endpoint, and aggregates surface only at n>=3.
"""

from __future__ import annotations

import hashlib
import hmac
import statistics
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.api.deps import DbSession
from app.audit.service import AuditService
from app.auth.dependencies import require_role, require_session, require_tenant
from app.consents.service import SCOPE_PULSE, has_active_consent
from app.core.config import settings
from app.metrics.service import is_peer_review
from app.models import Agreement, Member, PullRequest, PulseResponse, Review, Tenant

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["pulse"])

QUESTIONS = ("satisfaction", "learning", "support")
AGGREGATE_MIN_N = 3
GAP_MIN_N = 5
GAP_WINDOW_DAYS = 21


class PulseSubmit(BaseModel):
    satisfaction: int = Field(ge=1, le=5)
    learning: int = Field(ge=1, le=5)
    support: int = Field(ge=1, le=5)


def respondent_key_for(member_id: uuid.UUID, week_start: date) -> str:
    """Pseudonymous respondent key (ADR-011): HMAC with a pulse-domain key."""
    domain_key = hashlib.sha256(f"{settings.audit_hmac_secret}:pulse:v1".encode()).digest()
    message = f"{member_id}:{week_start.isoformat()}".encode()
    return hmac.new(domain_key, message, hashlib.sha256).hexdigest()


def _tenant(session: DbSession, slug: str) -> Tenant:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant


def team_today(tenant: Tenant) -> date:
    """Today's date in the team's time zone."""
    tz = ZoneInfo(tenant.timezone or "Asia/Ho_Chi_Minh")
    return datetime.now(UTC).astimezone(tz).date()


def _current_week_start(tenant: Tenant) -> date:
    today = team_today(tenant)
    return today - timedelta(days=today.weekday())


def _member(session: DbSession, tenant_id: uuid.UUID, github_id: int) -> Member:
    member = session.exec(
        select(Member).where(Member.tenant_id == tenant_id, Member.github_id == github_id)
    ).first()
    if member is None:
        raise HTTPException(status_code=403, detail="member record not found")
    return member


@router.post("/pulse/responses", status_code=status.HTTP_201_CREATED)
def submit_pulse(
    session: DbSession, request: Request, slug: str, payload: PulseSubmit
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member")
    tenant = _tenant(session, slug)
    member = _member(session, tenant.id, current.github_id)
    if not has_active_consent(session, member.id, SCOPE_PULSE, tenant_id=tenant.id):
        raise HTTPException(
            status_code=403,
            detail="active pulse consent is required to submit a pulse response",
        )
    week_start = _current_week_start(tenant)
    response = PulseResponse(
        tenant_id=tenant.id,
        week_start=week_start,
        respondent_key=respondent_key_for(member.id, week_start),
        satisfaction=payload.satisfaction,
        learning=payload.learning,
        support=payload.support,
    )
    session.add(response)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="already submitted for this week") from exc
    AuditService().append(
        session,
        tenant_id=tenant.id,
        actor_id=current.login,
        action="pulse.submitted",
        resource=f"pulse:{week_start.isoformat()}",
        request_payload={"week_start": week_start.isoformat()},
    )
    session.commit()
    session.refresh(response)
    # Deliberately no respondent_key and no answers in the response.
    return {"id": str(response.id), "week_start": week_start.isoformat(), "submitted": True}


@router.get("/pulse/aggregate")
def pulse_aggregate(
    session: DbSession,
    request: Request,
    slug: str,
    week_start: date | None = None,
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant = _tenant(session, slug)
    week = week_start or _current_week_start(tenant)
    rows = session.exec(
        select(PulseResponse).where(
            PulseResponse.tenant_id == tenant.id,
            PulseResponse.week_start == week,
        )
    ).all()
    n = len(rows)
    questions: dict[str, Any] = {}
    for question in QUESTIONS:
        if n >= AGGREGATE_MIN_N:
            mean = sum(getattr(row, question) for row in rows) / n
            questions[question] = {"mean": round(mean, 3), "suppressed": False}
        else:
            questions[question] = {"mean": None, "suppressed": True}
    # ADR-011: below the reporting floor the API never discloses exact
    # respondent counts of 1 or 2. `None` means "suppressed, count withheld";
    # 0 is safe to disclose because it only says "nobody answered".
    respondents: int | None = n if n == 0 or n >= AGGREGATE_MIN_N else None
    return {
        "week_start": week.isoformat(),
        "respondents": respondents,
        "suppressed": n < AGGREGATE_MIN_N,
        "questions": questions,
    }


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
    if not hours:
        return 0, None
    return len(hours), float(statistics.median(hours))


@router.get("/pulse/perception-gap")
def perception_gap(session: DbSession, request: Request, slug: str) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant = _tenant(session, slug)
    now = datetime.now(UTC)
    window_start = now - timedelta(days=GAP_WINDOW_DAYS)

    pr_n, median_cycle = _median_cycle_hours(session, tenant.id, window_start, now)

    today = _current_week_start(tenant)
    agreement = session.exec(
        select(Agreement).where(
            Agreement.tenant_id == tenant.id,
            Agreement.metric_key == "target_cycle_hours",
            Agreement.active_from <= today,
        )
    ).all()
    active = [a for a in agreement if a.active_to is None or a.active_to >= today]
    target_source = "agreement"
    target_cycle = active[-1].target if active else None
    if target_cycle is None:
        _baseline_n, baseline_median = _median_cycle_hours(
            session, tenant.id, now - timedelta(days=GAP_WINDOW_DAYS * 2), now
        )
        target_cycle = baseline_median
        target_source = "baseline_6w"

    reviews = session.exec(
        select(Review).where(
            Review.tenant_id == tenant.id,
            cast(Any, Review.submitted_at) >= window_start,
            cast(Any, Review.submitted_at) < now,
        )
    ).all()
    pr_ids = {review.pr_id for review in reviews}
    pr_author_by_id: dict[uuid.UUID, str | None] = {}
    if pr_ids:
        pr_rows = session.exec(
            select(PullRequest).where(
                PullRequest.tenant_id == tenant.id,
                cast(Any, PullRequest.id).in_(pr_ids),
            )
        ).all()
        pr_author_by_id = {pr.id: pr.author_login for pr in pr_rows}
    reviewer_counts: dict[str, int] = {}
    for review in reviews:
        if not is_peer_review(
            review.reviewer_login,
            pr_author_by_id.get(review.pr_id),
            require_reviewer_login=True,
        ):
            continue
        login = (review.reviewer_login or "").strip()
        reviewer_counts[login] = reviewer_counts.get(login, 0) + 1
    review_n = sum(reviewer_counts.values())
    hhi = sum((count / review_n) ** 2 for count in reviewer_counts.values()) if review_n else None

    base: dict[str, Any] = {
        "window_start": window_start.isoformat(),
        "window_end": now.isoformat(),
        "min_n": GAP_MIN_N,
        "merged_prs": pr_n,
        "reviews_counted": review_n,
        "target_source": target_source,
    }
    if pr_n < GAP_MIN_N or review_n < GAP_MIN_N or median_cycle is None or target_cycle is None:
        return {
            **base,
            "status": "insufficient_data",
            "flow_score": None,
            "collab_score": None,
            "composite": None,
        }

    flow_score = 1.0 - min(median_cycle / target_cycle, 1.0)
    collab_score = 1.0 - (hhi or 0.0)
    return {
        **base,
        "status": "measured",
        "median_cycle_hours": median_cycle,
        "target_cycle_hours": target_cycle,
        "flow_score": round(flow_score, 4),
        "hhi": round(hhi or 0.0, 4),
        "collab_score": round(collab_score, 4),
        "composite": round(0.5 * flow_score + 0.5 * collab_score, 4),
    }
