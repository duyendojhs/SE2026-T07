"""Weekly summary endpoint with cited facts (FR-10, ADR-005, #146).

Builds pure metric facts and pending findings for one tenant, then asks
the summary service for a grounded narrative. The LLM only interprets
code-computed facts; any provider failure or invalid output falls back
to the deterministic template, and an empty tenant is refused without
calling the provider.

Response:
- ``status``: ``llm`` | ``template`` | ``refusal``
- ``text``: narrative (or template/refusal sentence)
- ``provider``: provider name (or ``none`` when refused)
- ``citations``: ``[{fact_id, text}]`` for every fact cited in the text
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, cast

from fastapi import APIRouter, HTTPException, Query, Request
from sqlmodel import select

from app.ai import (
    SummaryProvider,
    build_facts,
    generate_weekly_summary,
)
from app.ai.providers import build_provider
from app.ai.validator import CITATION_RE
from app.api.deps import DbSession
from app.api.findings import _finding_dict
from app.auth.dependencies import require_role, require_session, require_tenant
from app.core.config import settings
from app.metrics.service import prs_awaiting_review, team_snapshot
from app.metrics.snapshot import build_tenant_facts
from app.models import Finding, Tenant

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["summary"])

NO_FACTS_PROVIDER = "none"


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def get_provider() -> SummaryProvider:
    """Return the configured provider (mock while LLM is disabled)."""

    return build_provider()


def _is_empty_tenant(facts: Any) -> bool:
    return not (
        facts.prs
        or facts.issues
        or facts.reviews
        or facts.comments
        or facts.commits
    )


def _cited_ids(result: Any) -> list[str]:
    if result.status == "llm" and result.cited_fact_ids:
        ids = list(result.cited_fact_ids)
    else:
        ids = [f"F{match}" for match in CITATION_RE.findall(result.text)]
    seen: set[str] = set()
    ordered: list[str] = []
    for fact_id in ids:
        if fact_id not in seen:
            seen.add(fact_id)
            ordered.append(fact_id)
    return ordered


def _citations(facts: list[Any], result: Any) -> list[dict[str, str]]:
    by_id = {fact.fact_id: fact.text for fact in facts}
    return [
        {"fact_id": fact_id, "text": by_id[fact_id]}
        for fact_id in _cited_ids(result)
        if fact_id in by_id
    ]


@router.get("/weekly-summary")
def weekly_summary(
    session: DbSession,
    request: Request,
    slug: str,
    as_of: Annotated[datetime | None, Query()] = None,
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    effective_as_of = (as_of or datetime.now(UTC)).astimezone(UTC)

    tenant_facts = build_tenant_facts(session, tenant_id, effective_as_of)
    if _is_empty_tenant(tenant_facts):
        result = generate_weekly_summary(
            [], [], provider=get_provider(), week_label=slug
        )
        return {
            "status": result.status,
            "text": result.text,
            "provider": result.provider if result.status != "refusal" else NO_FACTS_PROVIDER,
            "citations": [],
        }

    metrics = team_snapshot(
        tenant_facts.pr_facts,
        tenant_facts.issue_facts,
        tenant_facts.review_facts,
        effective_as_of,
    )
    metrics.append(
        prs_awaiting_review(
            tenant_facts.pr_facts, tenant_facts.review_facts, effective_as_of
        )
    )
    finding_rows = session.exec(
        select(Finding)
        .where(
            Finding.tenant_id == tenant_id,
            Finding.deleted_at == None,
            Finding.status != "resolved",
        )
        .order_by(cast(Any, Finding.priority_score).desc())
    ).all()
    findings: list[dict[str, Any]] = [_finding_dict(row) for row in finding_rows]

    result = generate_weekly_summary(
        metrics,
        findings,
        provider=get_provider(),
        week_label=slug,
        timeout_seconds=settings.llm_timeout_seconds,
        max_tokens=settings.llm_max_tokens,
    )
    facts = build_facts(metrics, findings)
    return {
        "status": result.status,
        "text": result.text,
        "provider": result.provider,
        "citations": _citations(facts, result),
    }
