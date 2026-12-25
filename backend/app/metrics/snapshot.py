"""Tenant metadata fact snapshot shared by exports, dashboard and rules.

Builds pure metric facts from stored rows for one tenant. No LLM, no
per-person fields in any returned fact. Reviews and comments are keyed by
``(repo_id, number)`` so PR #1 / issue #1 in two repositories of the same
tenant never collide.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlmodel import Session, select

from app.metrics.service import IssueFact, PrFact, ReviewFact
from app.models import Comment, Commit, Issue, PullRequest, Repository, Review


@dataclass
class TenantFacts:
    tenant_id: uuid.UUID
    as_of: datetime
    prs: list[PullRequest] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)
    comments: list[Comment] = field(default_factory=list)
    commits: list[Commit] = field(default_factory=list)
    pr_facts: list[PrFact] = field(default_factory=list)
    issue_facts: list[IssueFact] = field(default_factory=list)
    review_facts: list[ReviewFact] = field(default_factory=list)
    comment_times: dict[tuple[uuid.UUID, str, int], list[datetime]] = field(default_factory=dict)


def _last_activity(
    created_at: datetime,
    candidates: list[datetime],
    as_of: datetime,
) -> datetime:
    created = _utc(created_at)
    limit = _utc(as_of)
    values = [created, *[value for value in (_utc(v) for v in candidates) if value <= limit]]
    return max(values)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def build_tenant_facts(session: Session, tenant_id: uuid.UUID, as_of: datetime) -> TenantFacts:
    """Load one tenant's metadata rows and derive deterministic metric facts."""

    effective_as_of = _utc(as_of)
    facts = TenantFacts(tenant_id=tenant_id, as_of=effective_as_of)
    facts.prs = list(
        session.exec(select(PullRequest).where(PullRequest.tenant_id == tenant_id)).all()
    )
    facts.issues = list(session.exec(select(Issue).where(Issue.tenant_id == tenant_id)).all())
    facts.reviews = list(session.exec(select(Review).where(Review.tenant_id == tenant_id)).all())
    facts.comments = list(session.exec(select(Comment).where(Comment.tenant_id == tenant_id)).all())
    facts.commits = list(session.exec(select(Commit).where(Commit.tenant_id == tenant_id)).all())
    repos = list(session.exec(select(Repository).where(Repository.tenant_id == tenant_id)).all())
    repo_names = {repo.id: repo.full_name for repo in repos}

    pr_by_id = {pr.id: pr for pr in facts.prs}
    review_times_by_pr: dict[tuple[str, int], list[datetime]] = {}
    for review in facts.reviews:
        pr = pr_by_id.get(review.pr_id)
        if pr is None or review.submitted_at is None:
            continue
        key = (str(pr.repo_id), pr.number)
        review_times_by_pr.setdefault(key, []).append(review.submitted_at)
        facts.review_facts.append(
            ReviewFact(
                pr_number=pr.number,
                reviewer_login=review.reviewer_login or "",
                submitted_at=review.submitted_at,
                state=review.state,
                repo_id=str(pr.repo_id),
                author_login=pr.author_login,
            )
        )

    commit_times_by_pr: dict[uuid.UUID, list[datetime]] = {}
    for commit in facts.commits:
        if commit.pr_id is not None:
            commit_times_by_pr.setdefault(commit.pr_id, []).append(commit.committed_at)

    for comment in facts.comments:
        facts.comment_times.setdefault(
            (comment.repo_id, comment.parent_type, comment.parent_id), []
        ).append(comment.updated_at)

    facts.pr_facts = [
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
                    *review_times_by_pr.get((str(pr.repo_id), pr.number), []),
                    *commit_times_by_pr.get(pr.id, []),
                    *facts.comment_times.get((pr.repo_id, "pr", pr.number), []),
                ],
                effective_as_of,
            ),
            repo_id=str(pr.repo_id),
            additions=pr.additions,
            deletions=pr.deletions,
        )
        for pr in facts.prs
    ]
    facts.issue_facts = [
        IssueFact(
            number=issue.number,
            state=issue.state,
            created_at=issue.created_at,
            closed_at=issue.closed_at,
            last_activity_at=_last_activity(
                issue.created_at,
                facts.comment_times.get((issue.repo_id, "issue", issue.number), []),
                effective_as_of,
            ),
            milestone_title=issue.milestone_title,
            milestone_assigned_at=issue.milestone_assigned_at,
            milestone_due_on=issue.milestone_due_on,
            repo_id=str(issue.repo_id),
            repo_full_name=repo_names.get(issue.repo_id),
        )
        for issue in facts.issues
    ]
    return facts
