"""Read-only tenant-scoped DES review-policy simulator endpoint (FR-17, ADR-007, #72)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from sqlmodel import select

from app.api.deps import DbSession
from app.auth.dependencies import require_role, require_session, require_tenant
from app.metrics.service import is_bot, is_peer_review
from app.models import PullRequest, Review, Tenant
from app.simulator.engine import run_review_24h_simulation
from app.simulator.models import SimPrFact, SimReviewFact

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["simulator"])


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@router.get("/simulator/review-24h")
def simulate_review_24h(
    session: DbSession,
    request: Request,
    slug: str,
    weeks: Annotated[int, Query(ge=1, le=26)] = 8,
    seed: Annotated[int, Query(ge=0, le=2_147_483_647)] = 42,
    runs: Annotated[int, Query(ge=10, le=1000)] = 200,
    policy_cap_hours: Annotated[float, Query(gt=0.0, le=168.0)] = 24.0,
) -> dict[str, Any]:
    """Run conditional team-level DES for a first-review cap policy (ADR-007).

    Returns strictly team/workspace aggregates — never member identities,
    per-PR traces, source code, or individual scores.
    """
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)

    window_end = datetime.now(UTC)
    window_start = window_end - timedelta(weeks=weeks)

    prs = session.exec(select(PullRequest).where(PullRequest.tenant_id == tenant_id)).all()
    pr_by_id = {pr.id: pr for pr in prs}
    sim_prs = [
        SimPrFact(
            pr_id=str(pr.id),
            created_at=_utc(pr.created_at) or window_start,
            is_draft=pr.is_draft,
            merged_at=_utc(pr.merged_at),
            closed_at=_utc(pr.closed_at),
        )
        for pr in prs
    ]

    reviews = session.exec(select(Review).where(Review.tenant_id == tenant_id)).all()
    sim_reviews: list[SimReviewFact] = []
    for review in reviews:
        pr = pr_by_id.get(review.pr_id)
        submitted = _utc(review.submitted_at)
        if pr is None or submitted is None:
            continue
        bot_flag = is_bot(review.reviewer_login)
        self_reply = not bot_flag and not is_peer_review(review.reviewer_login, pr.author_login)
        sim_reviews.append(
            SimReviewFact(
                pr_id=str(pr.id),
                submitted_at=submitted,
                is_bot=bot_flag,
                is_self_reply=self_reply,
                state=review.state,
                event_id=str(review.id),
            )
        )

    result = run_review_24h_simulation(
        sim_prs,
        sim_reviews,
        window_start=window_start,
        window_end=window_end,
        seed=seed,
        runs=runs,
        policy_cap_hours=policy_cap_hours,
        calibration_mode="historical",
    )
    return result.to_dict()
