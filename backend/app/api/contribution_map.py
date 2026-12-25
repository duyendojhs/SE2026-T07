"""Contribution map endpoint (FR-16 backend, issue #43).

Person x activity raw counts only (ADR-009): PRs opened, reviews,
issues closed, commits on the default branch. Every role receives the
identical payload at the same depth. Bots are excluded. Members
without a current granted `contribution_map` consent are excluded
(ADR-013 item b; no default opt-in).

Stored-data definitions:
- `issues_closed`: closed issues attributed to the member who closed them
  (`closed_by_login`, from the webhook sender or the issue `closed_by`
  login). Legacy rows without closer attribution fall back to the current
  assignee list.
- `commits`: stored commits (default-branch backfill) by author login.
  Author email is never stored.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from sqlmodel import select

from app.api.deps import DbSession
from app.auth.dependencies import require_role, require_session, require_tenant
from app.contributions.service import (
    CONSENT_VERSION,
    MAP_CONSENT_SCOPE,
    activities_for_members,
    attributed_closed_counts,
    build_contribution_map,
    count_by_login,
)
from app.metrics.service import is_peer_review
from app.models import Commit, Consent, Issue, Member, PullRequest, Review, Tenant

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["contribution-map"])


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def _consented_member_logins(session: DbSession, tenant_id: uuid.UUID) -> list[str]:
    members = session.exec(
        select(Member).where(Member.tenant_id == tenant_id, Member.active == True)
    ).all()
    logins: list[str] = []
    for member in members:
        consent = session.exec(
            select(Consent).where(
                Consent.member_id == member.id,
                Consent.scope_item == MAP_CONSENT_SCOPE,
                Consent.consent_version == CONSENT_VERSION,
                Consent.withdrawn_at == None,
            )
        ).first()
        if consent is not None:
            logins.append(member.login)
    return logins


def _commit_reliability(session: DbSession, tenant_id: uuid.UUID) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    commits = session.exec(select(Commit).where(Commit.tenant_id == tenant_id)).all()
    if any(commit.author_login is None for commit in commits):
        reasons.append("commits_without_author_login")
    stored_shas = {commit.sha for commit in commits}
    merged_prs = session.exec(
        select(PullRequest).where(
            PullRequest.tenant_id == tenant_id,
            PullRequest.merged_at != None,
            PullRequest.merge_commit_sha != None,
        )
    ).all()
    if any(
        pr.merge_commit_sha is not None and pr.merge_commit_sha not in stored_shas
        for pr in merged_prs
    ):
        reasons.append("squash_merge_sha_not_in_stored_commits")
    return (len(reasons) == 0, reasons)


@router.get("/contribution-map")
def contribution_map(session: DbSession, request: Request, slug: str) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)

    logins = _consented_member_logins(session, tenant_id)
    allowed = set(logins)

    prs = session.exec(select(PullRequest).where(PullRequest.tenant_id == tenant_id)).all()
    pr_author_by_id = {pr.id: pr.author_login for pr in prs}
    prs_opened = count_by_login([pr.author_login for pr in prs if pr.author_login in allowed])

    reviews = session.exec(select(Review).where(Review.tenant_id == tenant_id)).all()
    review_counts = count_by_login(
        [
            r.reviewer_login
            for r in reviews
            if r.reviewer_login in allowed
            and is_peer_review(r.reviewer_login, pr_author_by_id.get(r.pr_id))
        ]
    )

    closed_issues = session.exec(
        select(Issue).where(Issue.tenant_id == tenant_id, Issue.state == "closed")
    ).all()
    attributed_rows: list[tuple[str | None, list[str]]] = []
    for issue in closed_issues:
        if issue.closed_by_login:
            closer = issue.closed_by_login if issue.closed_by_login in allowed else ""
            attributed_rows.append((closer, []))
        else:
            attributed_rows.append(
                (
                    None,
                    [login for login in issue.assignee_logins if login in allowed],
                )
            )
    issue_counts = attributed_closed_counts(attributed_rows)

    commits = session.exec(select(Commit).where(Commit.tenant_id == tenant_id)).all()
    commit_counts = count_by_login([c.author_login for c in commits if c.author_login in allowed])

    reliable, reasons = _commit_reliability(session, tenant_id)
    activities = activities_for_members(
        logins, prs_opened, review_counts, issue_counts, commit_counts
    )
    return build_contribution_map(activities, reliable, reasons)
