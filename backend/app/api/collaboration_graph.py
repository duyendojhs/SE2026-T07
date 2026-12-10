"""Collaboration graph endpoint (FR-16b, issue #63).

Nodes are consented members and modules from `pr_files` paths.
Edges carry counts only. Bots never appear as person nodes. When no
`pr_files` rows exist, module nodes and module edges are absent and
member review edges still return.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from sqlmodel import select

from app.api.contribution_map import _consented_member_logins
from app.api.deps import DbSession
from app.auth.dependencies import require_role, require_session, require_tenant
from app.graph.service import build_graph, module_of_path
from app.models import PrFile, PullRequest, Review, Tenant

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["collaboration-graph"])


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


@router.get("/collaboration-graph")
def collaboration_graph(session: DbSession, request: Request, slug: str) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    logins = _consented_member_logins(session, tenant_id)
    allowed = set(logins)

    prs = session.exec(
        select(PullRequest).where(PullRequest.tenant_id == tenant_id)
    ).all()
    pr_by_id = {pr.id: pr for pr in prs}

    reviews = session.exec(select(Review).where(Review.tenant_id == tenant_id)).all()
    review_pairs: list[tuple[str, str]] = []
    for review in reviews:
        pr = pr_by_id.get(review.pr_id)
        if pr is None or review.reviewer_login is None or pr.author_login is None:
            continue
        if review.reviewer_login in allowed and pr.author_login in allowed:
            review_pairs.append((review.reviewer_login, pr.author_login))

    pr_files = session.exec(select(PrFile).where(PrFile.tenant_id == tenant_id)).all()
    member_modules: list[tuple[str, str]] = []
    modules_by_pr: dict[uuid.UUID, set[str]] = {}
    for pr_file in pr_files:
        module = module_of_path(pr_file.path)
        modules_by_pr.setdefault(pr_file.pr_id, set()).add(module)
        pr = pr_by_id.get(pr_file.pr_id)
        if pr is not None and pr.author_login in allowed:
            member_modules.append((pr.author_login, module))

    return build_graph(
        logins,
        review_pairs,
        member_modules,
        list(modules_by_pr.values()),
    )
