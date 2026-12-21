"""Tenant-scoped, allowlisted Q&A over metrics and team-level findings (FR-21)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import select

from app.ai.facts import CitedFact
from app.ai.mock import SummaryProvider
from app.ai.providers import build_provider
from app.ai.qa import (
    QAResult,
    generate_qa_answer,
    lookup_active_finding_facts,
    lookup_metric_facts,
    resolve_tool,
)
from app.api.deps import DbSession
from app.auth.dependencies import require_role, require_session, require_tenant
from app.models import Tenant

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["qa"])


class QARequest(BaseModel):
    question: Annotated[str, Field(min_length=1, max_length=500)]


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def get_provider() -> SummaryProvider:
    """Use the configured, budgeted provider or the deterministic mock."""

    return build_provider()


def _citations(facts: list[CitedFact], result: QAResult) -> list[dict[str, str]]:
    by_id = {fact.fact_id: fact for fact in facts}
    return [
        {
            "fact_id": fact_id,
            "text": by_id[fact_id].text,
            "source": by_id[fact_id].source,
        }
        for fact_id in result.cited_fact_ids
        if fact_id in by_id
    ]


@router.post("/ask")
def ask_question(
    session: DbSession,
    request: Request,
    slug: str,
    payload: QARequest,
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    effective_as_of = datetime.now(UTC)

    tool = resolve_tool(payload.question)
    if tool is None:
        result = QAResult(
            status="refusal",
            text="I can answer only the allowlisted team metrics and active-findings questions.",
            provider="none",
            validation_errors=("unsupported question",),
        )
        facts: list[CitedFact] = []
    else:
        if tool.kind == "metric":
            facts = lookup_metric_facts(session, tenant_id, tool, effective_as_of)
        else:
            facts = lookup_active_finding_facts(session, tenant_id, tool)
        result = (
            generate_qa_answer(tool, facts)
            if not facts
            else generate_qa_answer(tool, facts, provider=get_provider())
        )

    return {
        "status": result.status,
        "text": result.text,
        "provider": result.provider,
        "tool": tool.name if tool is not None else None,
        "as_of": effective_as_of.isoformat(),
        "citations": _citations(facts, result),
    }
