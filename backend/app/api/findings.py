"""Findings API: list, detail, acknowledge (FR-08, issue #42).

Tenant is taken from the session only. Soft-deleted findings are
excluded. Acknowledge changes status only; it is idempotent and never
hard-deletes. The serializer is an explicit allowlist: no login,
email, or individual score/rank field can appear in a response.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Query, Request
from sqlmodel import select

from app.api.deps import DbSession
from app.audit.service import AuditService
from app.auth.dependencies import require_role, require_session, require_tenant
from app.metrics.cache import invalidate_dashboard_cache
from app.models import Finding, Repository, Tenant
from app.rules.review_depth import parse_review_depth_dedupe_key
from app.rules.runner import lookup_rule_meta

router = APIRouter(prefix="/api/v1/tenants/{slug}", tags=["findings"])


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def _repo_full_name(session: DbSession, repo_id: uuid.UUID | None) -> str | None:
    if repo_id is None:
        return None
    repo = session.get(Repository, repo_id)
    return repo.full_name if repo is not None else None


def _evidence_links(finding: Finding, repo_full_name: str | None) -> list[str]:
    evidence = dict(finding.evidence_json)
    if finding.rule_id == "review_too_fast":
        identity = parse_review_depth_dedupe_key(
            finding.rule_id, finding.rule_version, finding.dedupe_key
        )
        if identity is None:
            return []
        repo_id, pr_number = identity
        explicit_names = {
            evidence[key]
            for key in ("repo_full_name", "repo")
            if isinstance(evidence.get(key), str) and evidence[key]
        }
        if len(explicit_names) > 1:
            return []
        explicit_repo = next(iter(explicit_names), None)
        if repo_id is None:
            repo = explicit_repo
        else:
            if repo_id != finding.repo_id or repo_full_name is None:
                return []
            if explicit_repo is not None and explicit_repo != repo_full_name:
                return []
            repo = repo_full_name
        if not repo:
            return []
        return [f"https://github.com/{repo}/pull/{pr_number}"]
    repo = (
        evidence.get("repo")
        if isinstance(evidence.get("repo"), str) and evidence.get("repo")
        else evidence.get("repo_full_name")
        if isinstance(evidence.get("repo_full_name"), str) and evidence.get("repo_full_name")
        else repo_full_name
    )
    if not repo:
        return []
    links: list[str] = []

    def add(kind: str, number: Any) -> None:
        if isinstance(number, int) and not isinstance(number, bool):
            link = f"https://github.com/{repo}/{kind}/{number}"
            if link not in links:
                links.append(link)

    for source in (evidence, finding.metrics_json):
        add("pull", source.get("pr_number"))
        add("issues", source.get("issue_number"))
        for number in source.get("pr_numbers") or []:
            add("pull", number)
        for number in source.get("issue_numbers") or []:
            add("issues", number)
    return links


def _finding_dict(finding: Finding, repo_full_name: str | None = None) -> dict[str, Any]:
    rule_meta = lookup_rule_meta(finding.rule_id, finding.rule_version)
    metrics = dict(finding.metrics_json)
    if "weak_signal" not in metrics and isinstance(metrics.get("n"), (int, float)):
        metrics["weak_signal"] = int(metrics["n"]) < 6
    return {
        "id": str(finding.id),
        "rule_id": finding.rule_id,
        "rule_version": finding.rule_version,
        "severity": finding.severity,
        "confidence": finding.confidence,
        "priority_score": finding.priority_score,
        "status": finding.status,
        "title": finding.title,
        "description": finding.description,
        "scope": rule_meta.scope if rule_meta is not None else None,
        "action": rule_meta.action if rule_meta is not None else None,
        "falsification": rule_meta.falsification if rule_meta is not None else None,
        "evidence": dict(finding.evidence_json),
        "metrics": metrics,
        "evidence_links": _evidence_links(finding, repo_full_name),
        "dedupe_key": finding.dedupe_key,
        "detected_at": finding.detected_at.isoformat(),
        "resolved_at": finding.resolved_at.isoformat() if finding.resolved_at else None,
    }


def _get_finding(session: DbSession, tenant_id: uuid.UUID, finding_id: uuid.UUID) -> Finding:
    finding = session.get(Finding, finding_id)
    if finding is None or finding.tenant_id != tenant_id or finding.deleted_at is not None:
        raise HTTPException(status_code=404, detail="finding not found")
    return finding


@router.get("/findings")
def list_findings(
    session: DbSession,
    request: Request,
    slug: str,
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    rule_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> list[dict[str, Any]]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    query = select(Finding).where(
        Finding.tenant_id == tenant_id,
        Finding.deleted_at == None,
    )
    if status_filter:
        query = query.where(Finding.status == status_filter)
    if severity:
        query = query.where(Finding.severity == severity)
    if rule_id:
        query = query.where(Finding.rule_id == rule_id)
    query = query.order_by(
        cast(Any, Finding.priority_score).desc(),
        cast(Any, Finding.detected_at).desc(),
    ).limit(limit)
    rows = session.exec(query).all()
    return [_finding_dict(row, _repo_full_name(session, row.repo_id)) for row in rows]


@router.get("/findings/{finding_id}")
def finding_detail(
    session: DbSession, request: Request, slug: str, finding_id: uuid.UUID
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member", "viewer")
    tenant_id = _tenant_id(session, slug)
    finding = _get_finding(session, tenant_id, finding_id)
    return _finding_dict(finding, _repo_full_name(session, finding.repo_id))


@router.post("/findings/{finding_id}/acknowledge")
def acknowledge_finding(
    session: DbSession, request: Request, slug: str, finding_id: uuid.UUID
) -> dict[str, Any]:
    current = require_tenant(slug, require_session(request))
    require_role(current, "owner", "member")
    tenant_id = _tenant_id(session, slug)
    finding = _get_finding(session, tenant_id, finding_id)
    # Lock and re-read: a rule run may be resolving this row. FOR NO KEY UPDATE is the
    # lock the status update takes anyway, always before the audit append's lock.
    session.refresh(finding, with_for_update={"key_share": True})
    # Acknowledging would keep resolved_at, so the rule runner could never resolve it again.
    if finding.status == "resolved":
        raise HTTPException(status_code=409, detail="This finding is already resolved.")
    if finding.status != "acknowledged":
        finding.status = "acknowledged"
        session.add(finding)
        session.flush()
        AuditService().append(
            session,
            tenant_id=tenant_id,
            actor_id=current.login,
            action="finding.acknowledged",
            resource=f"finding:{finding.rule_id}@v{finding.rule_version}",
            request_payload={"dedupe_key": finding.dedupe_key},
        )
        session.commit()
        session.refresh(finding)
        invalidate_dashboard_cache(tenant_id)
    return _finding_dict(finding, _repo_full_name(session, finding.repo_id))
