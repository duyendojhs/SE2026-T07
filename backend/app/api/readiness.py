"""Readiness map endpoint (FR-26, issue #62).

Module x member matrix from `pr_files` + reviews. Symmetric and
score-free. With no `pr_files` rows the feature is disabled cleanly:
`enabled` is false, the module list is empty, and no patch-content
fallback is used.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from sqlmodel import select

from app.api.contribution_map import _consented_member_logins
from app.api.deps import DbSession
from app.auth.dependencies import require_role, require_session, require_tenant
from app.models import PrFile, PullRequest, Repository, Review, Tenant
from app.readiness.service import (
    PrFileFact,
    PrReviewFact,
    build_readiness_matrix,
    matrix_to_dict,
)

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["readiness"])


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


@router.get("/readiness-map")
def readiness_map(session: DbSession, request: Request, slug: str) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    logins = _consented_member_logins(session, tenant_id)

    repos = session.exec(select(Repository).where(Repository.tenant_id == tenant_id)).all()
    repo_names = {repo.id: repo.full_name for repo in repos}
    prs = session.exec(select(PullRequest).where(PullRequest.tenant_id == tenant_id)).all()
    pr_by_id = {pr.id: pr for pr in prs}

    pr_files = session.exec(select(PrFile).where(PrFile.tenant_id == tenant_id)).all()
    files = [
        PrFileFact(
            pr_number=pr_by_id[pr_file.pr_id].number,
            path=pr_file.path,
            author_login=pr_by_id[pr_file.pr_id].author_login or "",
            repo_id=str(pr_by_id[pr_file.pr_id].repo_id),
            repo_full_name=repo_names.get(pr_by_id[pr_file.pr_id].repo_id),
        )
        for pr_file in pr_files
        if pr_file.pr_id in pr_by_id and pr_by_id[pr_file.pr_id].author_login is not None
    ]

    reviews = session.exec(select(Review).where(Review.tenant_id == tenant_id)).all()
    review_facts = [
        PrReviewFact(
            pr_number=pr_by_id[review.pr_id].number,
            reviewer_login=review.reviewer_login or "",
            repo_id=str(pr_by_id[review.pr_id].repo_id),
            author_login=pr_by_id[review.pr_id].author_login,
        )
        for review in reviews
        if review.pr_id in pr_by_id and review.reviewer_login is not None
    ]

    matrix = build_readiness_matrix(files, review_facts, logins)
    return matrix_to_dict(matrix, logins)
