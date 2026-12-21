"""Review-depth evaluation service (FR-25, issue #50).

Evaluates the `review_too_fast` YAML rule per pull request from stored
metadata facts. The rule is independent of the AI flag (ADR-013 rule
3): the flag only controls whether an AI annotation is attached.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.rules.engine import evaluate_rule
from app.rules.models import RuleDefinition

INFERENCE_LIMIT = "self-declared signals only, not fraud detection"
_REVIEW_DEPTH_DEDUPE_KEY = re.compile(
    r"review_too_fast@v(?P<version>\d+):team:(?:repo-(?P<repo_id>[0-9a-fA-F-]{36}):)?pr-(?P<pr_number>\d+)"
)


def parse_review_depth_dedupe_key(
    rule_id: str, rule_version: int, dedupe_key: str
) -> tuple[uuid.UUID | None, int] | None:
    """Return canonical repository/PR identity for a valid review-depth key."""

    if rule_id != "review_too_fast":
        return None
    match = _REVIEW_DEPTH_DEDUPE_KEY.fullmatch(dedupe_key)
    if match is None or int(match.group("version")) != rule_version:
        return None
    pr_number = int(match.group("pr_number"))
    if pr_number < 1:
        return None
    repo_text = match.group("repo_id")
    if repo_text is None:
        return None, pr_number
    try:
        repo_id = uuid.UUID(repo_text)
    except ValueError:
        return None
    return repo_id, pr_number


@dataclass(frozen=True)
class PrReviewDepthFact:
    number: int
    additions: int
    deletions: int
    created_at: datetime
    first_approval_at: datetime | None
    review_comment_count: int
    ai_signal: bool = False
    ai_signal_reason: str | None = None
    repo_id: str | None = None


def first_approval_minutes(fact: PrReviewDepthFact) -> float | None:
    if fact.first_approval_at is None:
        return None
    return (fact.first_approval_at - fact.created_at).total_seconds() / 60.0


def build_review_depth_facts(fact: PrReviewDepthFact) -> dict[str, Any]:
    return {
        "pr_number": fact.number,
        "pr_changed_lines": fact.additions + fact.deletions,
        "first_approval_minutes": first_approval_minutes(fact),
        "review_comment_count": fact.review_comment_count,
    }


def evaluate_review_depth(
    rule: RuleDefinition,
    fact: PrReviewDepthFact,
    *,
    ai_flag_enabled: bool,
) -> dict[str, Any] | None:
    """Return the finding payload for one PR, or None when the rule does not fire.

    The payload never names a person. `ai_annotation` is present only
    when the workspace AI flag is on and the PR carries an AI signal.
    """
    facts = build_review_depth_facts(fact)
    identity = f"repo-{fact.repo_id}:pr-{fact.number}" if fact.repo_id else f"pr-{fact.number}"
    finding = evaluate_rule(rule, facts, scope_entity=identity)
    if finding is None:
        return None
    payload = finding.to_dict()
    payload["inference_limit"] = INFERENCE_LIMIT
    payload["pr_number"] = fact.number
    if fact.repo_id is not None:
        payload["repo_id"] = fact.repo_id
    payload["ai_annotation"] = (
        fact.ai_signal_reason or "ai_signal_present" if ai_flag_enabled and fact.ai_signal else None
    )
    return payload


def evaluate_review_depths(
    rule: RuleDefinition,
    facts: Sequence[PrReviewDepthFact],
    *,
    ai_flag_enabled: bool,
) -> list[dict[str, Any]]:
    results = [
        payload
        for fact in facts
        if (payload := evaluate_review_depth(rule, fact, ai_flag_enabled=ai_flag_enabled))
        is not None
    ]
    return sorted(
        results,
        key=lambda item: (
            -item["priority_score"],
            item["rule_id"],
            item["dedupe_key"],
        ),
    )


def facts_from_mapping(data: Mapping[str, Any]) -> PrReviewDepthFact:
    """Build a fact from plain metadata values (timestamps already parsed)."""
    return PrReviewDepthFact(
        number=int(data["number"]),
        additions=int(data["additions"]),
        deletions=int(data["deletions"]),
        created_at=data["created_at"],
        first_approval_at=data.get("first_approval_at"),
        review_comment_count=int(data.get("review_comment_count", 0)),
        ai_signal=bool(data.get("ai_signal", False)),
        ai_signal_reason=data.get("ai_signal_reason"),
        repo_id=str(data["repo_id"]) if data.get("repo_id") is not None else None,
    )
