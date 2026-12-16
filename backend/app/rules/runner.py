"""Persist deterministic rule findings for a tenant (FR-07, FR-08, #142).

Runs the shipped YAML team rules, per-PR `review_too_fast` (review depth)
and per-module `module_coverage_risk` over the tenant fact snapshot, then
upserts `Finding` rows by `(tenant_id, dedupe_key)`:

- new trigger -> insert as `open`
- still triggered -> refresh numbers/evidence, keep `acknowledged`
- resolved and triggered again -> reopen (`resolved_at=None`)
- no longer triggered -> `resolved` with `resolved_at=as_of`

Findings never contain logins, emails or per-person scores (I-04). The
LLM is never involved. Every run appends a `rules.evaluated` audit row.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

import app.rules as rules_package
from app.audit.service import AuditService
from app.ingestion.ai_signal import ai_flag_enabled
from app.metrics.cache import invalidate_dashboard_cache
from app.metrics.service import WEAK_SIGNAL_MIN_N, team_snapshot
from app.metrics.snapshot import build_tenant_facts
from app.models import Finding, Member, PrFile, Repository
from app.readiness.service import (
    PrFileFact,
    PrReviewFact,
    build_readiness_matrix,
    evaluate_coverage_risks,
    files_from_rows,
)
from app.rules.engine import build_facts, evaluate_rules
from app.rules.models import RuleDefinition, RuleFinding
from app.rules.registry import RuleRegistry
from app.rules.review_depth import PrReviewDepthFact, evaluate_review_depths

DEFINITIONS = Path(rules_package.__file__).parent / "definitions"
TEAM_RULES_MODULE = "module_coverage_risk"
TEAM_RULES_PER_PR = "review_too_fast"


@lru_cache
def get_registry() -> RuleRegistry:
    """Cached registry of the shipped rule YAML definitions."""

    return RuleRegistry.from_directory(DEFINITIONS)


def lookup_rule_meta(rule_id: str, version: int) -> RuleDefinition | None:
    """Return the rule definition for explainability fields, else None."""

    registry = get_registry()
    try:
        return registry.get(rule_id, version)
    except KeyError:
        return None


@dataclass
class RuleRunResult:
    tenant_id: uuid.UUID
    as_of: datetime
    triggered: int = 0
    created: int = 0
    updated: int = 0
    reopened: int = 0
    resolved: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": str(self.tenant_id),
            "as_of": self.as_of.isoformat(),
            "triggered": self.triggered,
            "created": self.created,
            "updated": self.updated,
            "reopened": self.reopened,
            "resolved": self.resolved,
        }


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _signal_n(payload: dict[str, Any]) -> int:
    evidence = payload.get("evidence") or {}
    for key, value in evidence.items():
        if key.endswith(".n") and isinstance(value, (int, float)):
            return int(value)
    if "pr_number" in evidence:
        return 1
    module_prs = evidence.get("module_pr_count")
    if isinstance(module_prs, (int, float)):
        return int(module_prs)
    return 0


def _enrich_metrics(payload: dict[str, Any]) -> dict[str, Any]:
    metrics = dict(payload.get("metrics") or {})
    n = _signal_n(payload)
    metrics["n"] = n
    metrics["weak_signal"] = n < WEAK_SIGNAL_MIN_N
    return metrics


def _team_payloads(
    registry: RuleRegistry, facts: dict[str, Any]
) -> list[RuleFinding]:
    rules = [
        rule
        for rule in registry.list()
        if rule.scope == "team" and rule.id != TEAM_RULES_PER_PR
    ]
    return evaluate_rules(rules, facts)


def _review_depth_payloads(
    registry: RuleRegistry,
    facts: Any,
    *,
    ai_flag: bool,
) -> list[dict[str, Any]]:
    try:
        rule = registry.get(TEAM_RULES_PER_PR)
    except KeyError:
        return []
    pr_ids = {pr.id: pr for pr in facts.prs}
    comments: dict[tuple[uuid.UUID, int], int] = {}
    for comment in facts.comments:
        if comment.parent_type != "pr":
            continue
        key = (comment.repo_id, comment.parent_id)
        comments[key] = comments.get(key, 0) + 1
    first_approval: dict[uuid.UUID, datetime] = {}
    for review in facts.reviews:
        submitted = review.submitted_at
        if submitted is None or review.state.upper() != "APPROVED":
            continue
        if not review.reviewer_login or review.reviewer_login.endswith("[bot]"):
            continue
        current = first_approval.get(review.pr_id)
        if current is None or _utc(submitted) < _utc(current):
            first_approval[review.pr_id] = submitted
    pr_facts = [
        PrReviewDepthFact(
            number=pr.number,
            additions=pr.additions,
            deletions=pr.deletions,
            created_at=pr.created_at,
            first_approval_at=first_approval.get(pr.id),
            review_comment_count=comments.get((pr.repo_id, pr.number), 0),
            ai_signal=pr.ai_signal,
            ai_signal_reason=pr.ai_signal_reason,
        )
        for pr in facts.prs
        if pr.id in pr_ids
    ]
    payloads = evaluate_review_depths(rule, pr_facts, ai_flag_enabled=ai_flag)
    for payload in payloads:
        scope_entity = str(payload.get("dedupe_key", "")).rsplit(":pr-", 1)
        if len(scope_entity) == 2 and scope_entity[1].isdigit():
            payload["pr_number"] = int(scope_entity[1])
    return payloads


def _coverage_payloads(
    session: Session,
    tenant_id: uuid.UUID,
    registry: RuleRegistry,
    facts: Any,
    *,
    ai_flag: bool,
) -> list[dict[str, Any]]:
    try:
        rule = registry.get(TEAM_RULES_MODULE)
    except KeyError:
        return []
    pr_by_id = {pr.id: pr for pr in facts.prs}
    file_rows: list[tuple[int, str, str | None]] = []
    ai_reason_by_module: dict[str, str] = {}
    pr_files = session.exec(
        select(PrFile).where(PrFile.tenant_id == tenant_id)
    ).all()
    from app.graph.service import module_of_path  # local import avoids cycle risk

    for row in pr_files:
        pr = pr_by_id.get(row.pr_id)
        if pr is None:
            continue
        file_rows.append((pr.number, row.path, pr.author_login))
        if ai_flag and pr.ai_signal and pr.ai_signal_reason:
            ai_reason_by_module.setdefault(module_of_path(row.path), pr.ai_signal_reason)
    files: list[PrFileFact] = files_from_rows(file_rows)
    review_facts = [
        PrReviewFact(pr_number=review.pr_number, reviewer_login=review.reviewer_login)
        for review in facts.review_facts
        if review.reviewer_login
    ]
    members = session.exec(
        select(Member).where(Member.tenant_id == tenant_id, Member.active == True)
    ).all()
    matrix = build_readiness_matrix(
        files, review_facts, [member.login for member in members]
    )
    return evaluate_coverage_risks(
        rule,
        matrix,
        ai_reason_by_module,
        ai_flag_enabled=ai_flag,
    )


def _repo_for_pr(facts: Any, payload: dict[str, Any]) -> uuid.UUID | None:
    number = payload.get("pr_number")
    if not isinstance(number, int):
        return None
    for pr in facts.prs:
        if pr.number == number:
            return pr.repo_id
    return None


def run_rules_for_tenant(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    as_of: datetime | None = None,
    registry: RuleRegistry | None = None,
    audit: bool = True,
) -> RuleRunResult:
    """Evaluate every shipped rule and upsert findings for one tenant."""

    effective_as_of = _utc(as_of or datetime.now(UTC))
    registry = registry or get_registry()
    facts = build_tenant_facts(session, tenant_id, effective_as_of)
    metrics = team_snapshot(
        facts.pr_facts, facts.issue_facts, facts.review_facts, effective_as_of
    )
    ai_flag = ai_flag_enabled(session, tenant_id)
    repos = session.exec(select(Repository).where(Repository.tenant_id == tenant_id)).all()
    single_repo_name = repos[0].full_name if len(repos) == 1 else None

    payloads: list[tuple[dict[str, Any], uuid.UUID | None, str | None]] = []
    for finding in _team_payloads(registry, build_facts(metrics)):
        payload = finding.to_dict()
        payloads.append((payload, None, single_repo_name))
    for payload in _review_depth_payloads(registry, facts, ai_flag=ai_flag):
        payloads.append((payload, _repo_for_pr(facts, payload), None))
    for payload in _coverage_payloads(
        session, tenant_id, registry, facts, ai_flag=ai_flag
    ):
        payloads.append((payload, None, single_repo_name))

    existing_rows = session.exec(
        select(Finding).where(Finding.tenant_id == tenant_id)
    ).all()
    by_key = {row.dedupe_key: row for row in existing_rows}
    result = RuleRunResult(tenant_id=tenant_id, as_of=effective_as_of)
    result.triggered = len(payloads)
    seen: set[str] = set()

    for payload, repo_id, repo_name in payloads:
        dedupe_key = str(payload["dedupe_key"])
        seen.add(dedupe_key)
        evidence = dict(payload.get("evidence") or {})
        if "pr_number" not in evidence and payload.get("pr_number") is not None:
            evidence["pr_number"] = payload["pr_number"]
        for extra in ("module", "ai_annotation", "inference_limit"):
            if payload.get(extra) is not None:
                evidence[extra] = payload[extra]
        if repo_name is not None:
            evidence.setdefault("repo_full_name", repo_name)
        metrics_json = _enrich_metrics(payload)
        row = by_key.get(dedupe_key)
        if row is None:
            row = Finding(
                tenant_id=tenant_id,
                repo_id=repo_id,
                rule_id=str(payload["rule_id"]),
                rule_version=int(payload["rule_version"]),
                severity=str(payload["severity"]),
                confidence=str(payload["confidence"]),
                priority_score=float(payload["priority_score"]),
                status="open",
                title=str(payload["title"])[:300],
                description=str(payload.get("action") or payload.get("falsification") or "")[
                    :2000
                ],
                evidence_json=evidence,
                metrics_json=metrics_json,
                dedupe_key=dedupe_key,
                detected_at=effective_as_of,
                resolved_at=None,
            )
            session.add(row)
            by_key[dedupe_key] = row
            result.created += 1
            continue
        if row.deleted_at is not None:
            continue
        was_resolved = row.status == "resolved" or row.resolved_at is not None
        row.repo_id = repo_id
        row.rule_id = str(payload["rule_id"])
        row.rule_version = int(payload["rule_version"])
        row.severity = str(payload["severity"])
        row.confidence = str(payload["confidence"])
        row.priority_score = float(payload["priority_score"])
        row.title = str(payload["title"])[:300]
        row.description = str(payload.get("action") or payload.get("falsification") or "")[:2000]
        row.evidence_json = evidence
        row.metrics_json = metrics_json
        if was_resolved:
            row.status = "open"
            row.resolved_at = None
            result.reopened += 1
        session.add(row)
        result.updated += 1

    for row in existing_rows:
        if row.dedupe_key in seen or row.deleted_at is not None:
            continue
        if row.status in {"open", "acknowledged"} and row.resolved_at is None:
            row.status = "resolved"
            row.resolved_at = effective_as_of
            session.add(row)
            result.resolved += 1

    session.flush()
    if audit:
        AuditService().append(
            session,
            tenant_id=tenant_id,
            actor_id="system:rules",
            action="rules.evaluated",
            resource=f"tenant:{tenant_id}",
            request_payload={
                "triggered": result.triggered,
                "created": result.created,
                "updated": result.updated,
                "reopened": result.reopened,
                "resolved": result.resolved,
                "as_of": effective_as_of.isoformat(),
            },
        )
    session.flush()
    invalidate_dashboard_cache(tenant_id)
    return result


def execute_rules(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    as_of: datetime | None = None,
) -> tuple[RuleRunResult | None, str | None]:
    """Run rules and commit; never break the caller's ingestion flow.

    On failure only the rule changes are rolled back and a short error
    string is returned so sync/webhook can report it without losing the
    already-committed metadata.
    """

    try:
        result = run_rules_for_tenant(session, tenant_id, as_of=as_of)
        session.commit()
        return result, None
    except Exception as exc:  # noqa: BLE001 - isolate rule failures from ingestion
        session.rollback()
        return None, f"rules: {type(exc).__name__}: {exc}"[:500]
