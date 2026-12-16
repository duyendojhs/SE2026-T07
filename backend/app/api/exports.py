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
from app.metrics.service import team_snapshot
from app.metrics.snapshot import build_tenant_facts
from app.models import Finding, Tenant

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["exports"])


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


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

    facts = build_tenant_facts(session, tenant_id, effective_as_of)
    metrics = team_snapshot(
        facts.pr_facts, facts.issue_facts, facts.review_facts, effective_as_of
    )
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
