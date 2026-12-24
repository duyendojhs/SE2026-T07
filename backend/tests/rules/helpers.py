"""Shared deterministic facts and helpers for the shipped rule tests."""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import app.rules as rules_package
from app.metrics import IssueFact, PrFact, ReviewFact, team_snapshot
from app.rules import RuleDefinition, RuleFinding, RuleRegistry, build_facts

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
DEFINITIONS = Path(rules_package.__file__).parent / "definitions"


@lru_cache
def registry() -> RuleRegistry:
    return RuleRegistry.from_directory(DEFINITIONS)


def facts(
    prs: list[PrFact] | None = None,
    issues: list[IssueFact] | None = None,
    reviews: list[ReviewFact] | None = None,
) -> dict[str, Any]:
    return build_facts(team_snapshot(prs or [], issues or [], reviews or [], AS_OF))


def open_pr(number: int, idle_days: int, *, is_draft: bool = False) -> PrFact:
    return PrFact(
        number=number,
        state="open",
        is_draft=is_draft,
        created_at=AS_OF - timedelta(days=idle_days + 1),
        last_activity_at=AS_OF - timedelta(days=idle_days),
    )


def reviews_for(counts: dict[str, int]) -> list[ReviewFact]:
    reviews: list[ReviewFact] = []
    number = 1
    for login, count in counts.items():
        for _ in range(count):
            reviews.append(ReviewFact(number, login, AS_OF - timedelta(hours=1)))
            number += 1
    return reviews


def latency_facts(pr_count: int, delay_hours: int) -> tuple[list[PrFact], list[ReviewFact]]:
    prs: list[PrFact] = []
    reviews: list[ReviewFact] = []
    for number in range(1, pr_count + 1):
        created = AS_OF - timedelta(days=3)
        prs.append(PrFact(number=number, state="open", is_draft=False, created_at=created))
        reviews.append(
            ReviewFact(number, "synthetic-reviewer", created + timedelta(hours=delay_hours))
        )
    return prs, reviews


def assert_finding_contract(finding: RuleFinding, rule: RuleDefinition) -> None:
    """Check common locked finding fields without asserting policy values twice."""
    assert finding.rule_id == rule.id
    assert finding.rule_version == rule.version
    assert finding.severity == rule.severity
    assert finding.scope == rule.scope
    assert finding.confidence == rule.confidence
    assert finding.action == rule.action
    assert finding.falsification == rule.falsification
    assert finding.priority_score >= 0
    assert finding.dedupe_key == f"{rule.id}@v{rule.version}:{rule.scope}"
    assert finding.evidence
