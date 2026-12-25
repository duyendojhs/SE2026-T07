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

import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, or_, select

import app.rules as rules_package
from app.audit.service import AuditService
from app.ingestion.ai_signal import ai_flag_enabled
from app.metrics.cache import invalidate_dashboard_cache
from app.metrics.service import WEAK_SIGNAL_MIN_N, team_snapshot
from app.metrics.snapshot import build_tenant_facts
from app.models import Agreement, Finding, Member, PrFile, PullRequest, Repository
from app.readiness.service import (
    PrFileFact,
    PrReviewFact,
    build_readiness_matrix,
    evaluate_coverage_risks,
)
from app.rules.agreement_catalog import ENFORCED_BY
from app.rules.engine import build_facts, evaluate_rules
from app.rules.models import RuleDefinition, RuleFinding
from app.rules.registry import RuleRegistry
from app.rules.review_depth import (
    PrReviewDepthFact,
    evaluate_review_depths,
    parse_review_depth_dedupe_key,
)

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


_RULE_AGREEMENT_KEYS = frozenset(
    key for key, target in ENFORCED_BY.items() if target.startswith("rule:")
)


def _load_agreement_overrides(
    session: Session,
    tenant_id: uuid.UUID,
    as_of_date: date,
) -> dict[str, float]:
    """Load active rule-backed tenant Agreement thresholds for ``as_of_date``."""

    rows = session.exec(
        select(Agreement)
        .where(
            Agreement.tenant_id == tenant_id,
            col(Agreement.metric_key).in_(_RULE_AGREEMENT_KEYS),
            Agreement.active_from <= as_of_date,
            or_(col(Agreement.active_to).is_(None), col(Agreement.active_to) >= as_of_date),
        )
        .order_by(col(Agreement.active_from).desc(), col(Agreement.id).asc())
    ).all()
    overrides: dict[str, float] = {}
    for row in rows:
        overrides.setdefault(row.metric_key, float(row.target))
    return overrides


def _team_payloads(
    registry: RuleRegistry,
    facts: dict[str, Any],
    *,
    threshold_overrides: Mapping[str, float] | None = None,
) -> list[RuleFinding]:
    rules = [
        rule for rule in registry.list() if rule.scope == "team" and rule.id != TEAM_RULES_PER_PR
    ]
    return evaluate_rules(rules, facts, threshold_overrides=threshold_overrides)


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
            repo_id=str(pr.repo_id),
        )
        for pr in facts.prs
        if pr.id in pr_ids
    ]
    payloads = evaluate_review_depths(rule, pr_facts, ai_flag_enabled=ai_flag)
    return payloads


def _coverage_payloads(
    session: Session,
    tenant_id: uuid.UUID,
    registry: RuleRegistry,
    facts: Any,
    *,
    ai_flag: bool,
    repos_by_id: Mapping[str, str],
) -> list[dict[str, Any]]:
    try:
        rule = registry.get(TEAM_RULES_MODULE)
    except KeyError:
        return []
    pr_by_id = {pr.id: pr for pr in facts.prs}
    files: list[PrFileFact] = []
    ai_reason_by_key: dict[tuple[str, str], str] = {}
    repos_by_module: dict[str, set[str]] = {}
    pr_files = session.exec(select(PrFile).where(PrFile.tenant_id == tenant_id)).all()
    from app.graph.service import module_of_path  # local import avoids cycle risk
    from app.metrics.service import is_bot

    for row in pr_files:
        pr = pr_by_id.get(row.pr_id)
        if pr is None or pr.author_login is None:
            continue
        repo_id_str = str(pr.repo_id)
        repo_full_name = repos_by_id.get(repo_id_str)
        files.append(
            PrFileFact(
                pr_number=pr.number,
                path=row.path,
                author_login=pr.author_login,
                repo_id=repo_id_str,
                repo_full_name=repo_full_name,
            )
        )
        raw_module = module_of_path(row.path)
        if not is_bot(pr.author_login):
            repos_by_module.setdefault(raw_module, set()).add(repo_id_str)
        if ai_flag and pr.ai_signal and pr.ai_signal_reason:
            ai_reason_by_key.setdefault((repo_id_str, raw_module), pr.ai_signal_reason)

    colliding_modules = {mod for mod, rids in repos_by_module.items() if len(rids) > 1}
    ai_reason_by_module: dict[str, str] = {}
    for (repo_id_str, raw_module), reason in ai_reason_by_key.items():
        if raw_module in colliding_modules:
            label = f"{repos_by_id.get(repo_id_str, repo_id_str)}/{raw_module}"
        else:
            label = raw_module
        ai_reason_by_module.setdefault(label, reason)

    review_facts = [
        PrReviewFact(
            pr_number=review.pr_number,
            reviewer_login=review.reviewer_login,
            repo_id=review.repo_id,
        )
        for review in facts.review_facts
        if review.reviewer_login
    ]
    members = session.exec(
        select(Member).where(Member.tenant_id == tenant_id, Member.active == True)
    ).all()
    matrix = build_readiness_matrix(files, review_facts, [member.login for member in members])
    return evaluate_coverage_risks(
        rule,
        matrix,
        ai_reason_by_module,
        ai_flag_enabled=ai_flag,
    )


logger = logging.getLogger(__name__)


def _legacy_pr_number(finding: Finding) -> int | None:
    identity = parse_review_depth_dedupe_key(
        finding.rule_id, finding.rule_version, finding.dedupe_key
    )
    if identity is None or identity[0] is not None:
        return None
    return identity[1]


def _explicit_legacy_repo(
    finding: Finding,
    candidate_repo_ids: set[uuid.UUID],
    repos_by_id: dict[uuid.UUID, Repository],
) -> uuid.UUID | None:
    evidence = finding.evidence_json
    explicit_id = evidence.get("repo_id")
    if explicit_id is not None:
        try:
            repo_id = uuid.UUID(str(explicit_id))
        except ValueError:
            repo_id = None
        if repo_id in candidate_repo_ids:
            return repo_id

    names = {
        value for key in ("repo_full_name", "repo") if isinstance((value := evidence.get(key)), str)
    }
    matches = {
        repo_id
        for repo_id in candidate_repo_ids
        if (repo := repos_by_id.get(repo_id)) is not None and repo.full_name in names
    }
    return next(iter(matches)) if len(matches) == 1 else None


def _reconcile_legacy_review_depth_findings(
    session: Session,
    tenant_id: uuid.UUID,
    as_of: datetime,
    prs: Sequence[PullRequest],
    existing_rows: Sequence[Finding],
    by_key: dict[str, Finding],
    repos: Sequence[Repository],
    result: RuleRunResult,
) -> set[uuid.UUID]:
    """Re-key provable legacy identities and protect ambiguous rows from lifecycle changes."""
    repos_by_id = {repo.id: repo for repo in repos}
    pr_repo_ids_by_number: dict[int, set[uuid.UUID]] = {}
    for pr in prs:
        pr_repo_ids_by_number.setdefault(pr.number, set()).add(pr.repo_id)

    protected_ids: set[uuid.UUID] = set()
    ambiguous_count = 0
    destination_conflict_count = 0
    for row in existing_rows:
        number = _legacy_pr_number(row)
        if number is None or row.deleted_at is not None:
            continue
        candidate_repo_ids = pr_repo_ids_by_number.get(number, set())
        if not candidate_repo_ids:
            continue
        if row.status == "resolved" or row.resolved_at is not None:
            continue

        # A unique current PR is safe only when the old FK agrees. With
        # duplicate PR numbers, only explicit repository provenance is safe.
        repo_id: uuid.UUID | None = None
        if len(candidate_repo_ids) == 1:
            only_repo_id = next(iter(candidate_repo_ids))
            if row.repo_id == only_repo_id:
                repo_id = only_repo_id
        if repo_id is None:
            repo_id = _explicit_legacy_repo(row, candidate_repo_ids, repos_by_id)
        if repo_id is None:
            protected_ids.add(row.id)
            ambiguous_count += 1
            continue

        new_key = f"review_too_fast@v{row.rule_version}:team:repo-{repo_id}:pr-{number}"
        current = by_key.get(new_key)
        if current is not None and current.id != row.id:
            if current.deleted_at is not None:
                protected_ids.add(row.id)
                destination_conflict_count += 1
                continue
            row.repo_id = repo_id
            row.evidence_json = {
                **row.evidence_json,
                "pr_number": number,
                "repo_full_name": repos_by_id[repo_id].full_name,
            }
            row.evidence_json.pop("repo_id", None)
            if row.status == "acknowledged" and current.status != "acknowledged":
                current.status = "acknowledged"
                current.resolved_at = None
                session.add(current)
            row.status = "resolved"
            row.resolved_at = as_of
            session.add(row)
            result.resolved += 1
            continue
        by_key.pop(row.dedupe_key, None)
        row.dedupe_key = new_key
        row.repo_id = repo_id
        row.evidence_json = {
            **row.evidence_json,
            "pr_number": number,
            "repo_full_name": repos_by_id[repo_id].full_name,
        }
        row.evidence_json.pop("repo_id", None)
        session.add(row)
        by_key[new_key] = row
    if ambiguous_count or destination_conflict_count:
        logger.warning(
            "review_depth.legacy_identity_ambiguous tenant_id=%s ambiguous_count=%d destination_conflict_count=%d",
            tenant_id,
            ambiguous_count,
            destination_conflict_count,
        )
    return protected_ids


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
    metrics = team_snapshot(facts.pr_facts, facts.issue_facts, facts.review_facts, effective_as_of)
    ai_flag = ai_flag_enabled(session, tenant_id)
    repos = session.exec(select(Repository).where(Repository.tenant_id == tenant_id)).all()
    single_repo_name = repos[0].full_name if len(repos) == 1 else None
    repos_by_id = {str(repo.id): repo.full_name for repo in repos}
    metrics_by_key = {metric.key: metric for metric in metrics}

    threshold_overrides = _load_agreement_overrides(session, tenant_id, effective_as_of.date())

    payloads: list[tuple[dict[str, Any], uuid.UUID | None, str | None]] = []
    for finding in _team_payloads(
        registry, build_facts(metrics), threshold_overrides=threshold_overrides
    ):
        payload = finding.to_dict()
        finding_repo_name = single_repo_name
        rule_id = str(payload["rule_id"])
        if rule_id == "stale_issue" and "stale_issue_count" in metrics_by_key:
            stale_meta = metrics_by_key["stale_issue_count"].meta
            if stale_meta.get("issue_numbers"):
                payload["evidence"] = {
                    **dict(payload.get("evidence") or {}),
                    "issue_numbers": list(stale_meta["issue_numbers"]),
                }
                stale_repo_id = stale_meta.get("repo_id")
                if isinstance(stale_repo_id, str) and stale_repo_id in repos_by_id:
                    finding_repo_name = repos_by_id[stale_repo_id]
        elif rule_id == "stale_pr" and "stale_pr_count" in metrics_by_key:
            stale_meta = metrics_by_key["stale_pr_count"].meta
            if stale_meta.get("pr_numbers"):
                payload["evidence"] = {
                    **dict(payload.get("evidence") or {}),
                    "pr_numbers": list(stale_meta["pr_numbers"]),
                }
                stale_repo_id = stale_meta.get("repo_id")
                if isinstance(stale_repo_id, str) and stale_repo_id in repos_by_id:
                    finding_repo_name = repos_by_id[stale_repo_id]
        payloads.append((payload, None, finding_repo_name))
    for payload in _review_depth_payloads(registry, facts, ai_flag=ai_flag):
        review_repo_id = uuid.UUID(str(payload["repo_id"]))
        payloads.append((payload, review_repo_id, None))
    for payload in _coverage_payloads(
        session, tenant_id, registry, facts, ai_flag=ai_flag, repos_by_id=repos_by_id
    ):
        cov_repo_id_str = payload.get("repo_id")
        cov_repo_id = uuid.UUID(str(cov_repo_id_str)) if cov_repo_id_str else None
        cov_repo_name = (
            repos_by_id.get(str(cov_repo_id_str)) if cov_repo_id_str else single_repo_name
        )
        payloads.append((payload, cov_repo_id, cov_repo_name))

    existing_rows = session.exec(select(Finding).where(Finding.tenant_id == tenant_id)).all()
    by_key = {row.dedupe_key: row for row in existing_rows}
    result = RuleRunResult(tenant_id=tenant_id, as_of=effective_as_of)
    result.triggered = len(payloads)
    seen: set[str] = set()
    protected_legacy_ids = _reconcile_legacy_review_depth_findings(
        session,
        tenant_id,
        effective_as_of,
        facts.prs,
        existing_rows,
        by_key,
        repos,
        result,
    )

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
                description=str(payload.get("action") or payload.get("falsification") or "")[:2000],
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
        if row.dedupe_key in seen or row.deleted_at is not None or row.id in protected_legacy_ids:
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
