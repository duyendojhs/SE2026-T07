"""Markdown progress export endpoint (FR-20, issue #71).

Computes the #39 team snapshot and reuses #42 finding payloads at one
`as_of`, then renders Markdown. Export contains aggregates and
team/module findings only: no login, email, or raw identifier.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, cast

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlmodel import select

from app.api.deps import DbSession
from app.api.findings import _finding_dict
from app.auth.dependencies import require_role, require_session, require_tenant
from app.exports.service import render_progress_markdown
from app.metrics.service import IssueFact, PrFact, ReviewFact, team_snapshot
from app.models import Comment, Commit, Finding, Issue, PullRequest, Review, Tenant

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["exports"])


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def _last_activity(
    created_at: datetime,
    candidates: list[datetime],
    as_of: datetime,
) -> datetime:
    values = [created_at, *[value for value in candidates if value <= as_of]]
    return max(values)


@router.get("/exports/progress.md")
def export_progress(
    session: DbSession,
    request: Request,
    slug: str,
    as_of: Annotated[datetime | None, Query()] = None,
) -> PlainTextResponse:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    effective_as_of = as_of or datetime.now(UTC)

    prs = session.exec(
        select(PullRequest).where(PullRequest.tenant_id == tenant_id)
    ).all()
    issues = session.exec(select(Issue).where(Issue.tenant_id == tenant_id)).all()
    reviews = session.exec(select(Review).where(Review.tenant_id == tenant_id)).all()
    comments = session.exec(select(Comment).where(Comment.tenant_id == tenant_id)).all()
    commits = session.exec(select(Commit).where(Commit.tenant_id == tenant_id)).all()

    pr_by_id = {pr.id: pr for pr in prs}
    review_times_by_pr: dict[int, list[datetime]] = {}
    review_facts: list[ReviewFact] = []
    for review in reviews:
        pr = pr_by_id.get(review.pr_id)
        if pr is None or review.submitted_at is None:
            continue
        review_times_by_pr.setdefault(pr.number, []).append(review.submitted_at)
        review_facts.append(
            ReviewFact(
                pr_number=pr.number,
                reviewer_login=review.reviewer_login or "",
                submitted_at=review.submitted_at,
                state=review.state,
            )
        )

    commit_times_by_pr: dict[uuid.UUID, list[datetime]] = {}
    for commit in commits:
        if commit.pr_id is not None:
            commit_times_by_pr.setdefault(commit.pr_id, []).append(commit.committed_at)

    comment_times: dict[tuple[str, int], list[datetime]] = {}
    for comment in comments:
        comment_times.setdefault((comment.parent_type, comment.parent_id), []).append(
            comment.updated_at
        )

    pr_facts = [
        PrFact(
            number=pr.number,
            state=pr.state,
            is_draft=pr.is_draft,
            created_at=pr.created_at,
            merged_at=pr.merged_at,
            closed_at=pr.closed_at,
            last_activity_at=_last_activity(
                pr.created_at,
                [
                    *review_times_by_pr.get(pr.number, []),
                    *commit_times_by_pr.get(pr.id, []),
                    *comment_times.get(("pr", pr.number), []),
                ],
                effective_as_of,
            ),
        )
        for pr in prs
    ]
    issue_facts = [
        IssueFact(
            number=issue.number,
            state=issue.state,
            created_at=issue.created_at,
            closed_at=issue.closed_at,
            last_activity_at=_last_activity(
                issue.created_at,
                comment_times.get(("issue", issue.number), []),
                effective_as_of,
            ),
        )
        for issue in issues
    ]

    metrics = team_snapshot(pr_facts, issue_facts, review_facts, effective_as_of)
    finding_rows = session.exec(
        select(Finding)
        .where(
            Finding.tenant_id == tenant_id,
            Finding.deleted_at == None,
            cast(Any, Finding.detected_at) <= effective_as_of,
        )
        .order_by(cast(Any, Finding.priority_score).desc())
    ).all()
    findings: list[dict[str, Any]] = [_finding_dict(row) for row in finding_rows]

    markdown = render_progress_markdown(slug, effective_as_of, metrics, findings)
    return PlainTextResponse(
        content=markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="progress-report.md"'},
    )
