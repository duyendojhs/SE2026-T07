"""Offline fixture tests for the first 5 YAML rules (issue #41).

Facts are built from #39 metrics over hand-made metadata fixtures.
Per rule: matching fixture fires, non-matching does not, one edge case.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import app.rules as rules_package
from app.metrics import IssueFact, PrFact, ReviewFact, team_snapshot
from app.rules import RuleRegistry, build_facts, evaluate_rule

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
DEFINITIONS = Path(rules_package.__file__).parent / "definitions"


def registry() -> RuleRegistry:
    return RuleRegistry.from_directory(DEFINITIONS)


def facts(
    prs: list[PrFact] | None = None,
    issues: list[IssueFact] | None = None,
    reviews: list[ReviewFact] | None = None,
) -> dict[str, object]:
    return build_facts(team_snapshot(prs or [], issues or [], reviews or [], AS_OF))


def open_pr(number: int, idle_days: int, **kwargs: object) -> PrFact:
    return PrFact(
        number=number,
        state="open",
        is_draft=bool(kwargs.get("is_draft", False)),
        created_at=AS_OF - timedelta(days=idle_days + 1),
        last_activity_at=AS_OF - timedelta(days=idle_days),
    )


def test_five_rules_registered_with_falsification() -> None:
    loaded = registry()
    rules = loaded.list()
    first_five = {"review_concentration", "review_latency", "stale_issue", "stale_pr", "wip_limit"}
    assert first_five.issubset({rule.id for rule in rules})
    assert all(rule.version == 1 for rule in rules)
    assert all(rule.evidence and rule.falsification for rule in rules)
    assert all(rule.scope == "team" for rule in rules if rule.id in first_five)


def test_stale_pr_fires_and_carries_evidence() -> None:
    rule = registry().get("stale_pr")
    finding = evaluate_rule(rule, facts(prs=[open_pr(1, idle_days=20)]))
    assert finding is not None
    assert finding.rule_version == 1
    assert finding.evidence["stale_pr_count"] == 1.0
    assert finding.evidence["stale_pr_count.meta.stale_after_days"] == 14


def test_stale_pr_no_fire_when_recent() -> None:
    rule = registry().get("stale_pr")
    assert evaluate_rule(rule, facts(prs=[open_pr(1, idle_days=1)])) is None


def test_stale_pr_edge_exactly_14_days_idle_fires() -> None:
    rule = registry().get("stale_pr")
    assert evaluate_rule(rule, facts(prs=[open_pr(1, idle_days=14)])) is not None
    assert evaluate_rule(rule, facts(prs=[open_pr(1, idle_days=13)])) is None


def test_stale_issue_fires_and_no_fire_when_recent() -> None:
    rule = registry().get("stale_issue")
    stale = IssueFact(
        1, "open", AS_OF - timedelta(days=30), last_activity_at=AS_OF - timedelta(days=15)
    )
    recent = IssueFact(2, "open", AS_OF - timedelta(days=30), last_activity_at=AS_OF)
    assert evaluate_rule(rule, facts(issues=[stale])) is not None
    assert evaluate_rule(rule, facts(issues=[recent])) is None


def test_wip_limit_fires_above_five() -> None:
    rule = registry().get("wip_limit")
    six_open = [open_pr(i, idle_days=0) for i in range(1, 7)]
    finding = evaluate_rule(rule, facts(prs=six_open))
    assert finding is not None
    assert finding.evidence["wip_count"] == 6.0


def test_wip_limit_edge_exactly_five_does_not_fire() -> None:
    rule = registry().get("wip_limit")
    five_open = [open_pr(i, idle_days=0) for i in range(1, 6)]
    assert evaluate_rule(rule, facts(prs=five_open)) is None
    six_drafts = [open_pr(i, idle_days=0, is_draft=True) for i in range(1, 7)]
    assert evaluate_rule(rule, facts(prs=six_drafts)) is None


def reviews_for(counts: dict[str, int]) -> list[ReviewFact]:
    reviews: list[ReviewFact] = []
    number = 1
    for login, count in counts.items():
        for _ in range(count):
            reviews.append(ReviewFact(number, login, AS_OF - timedelta(hours=1)))
            number += 1
    return reviews


def test_review_concentration_fires_on_single_reviewer() -> None:
    rule = registry().get("review_concentration")
    finding = evaluate_rule(rule, facts(reviews=reviews_for({"alice": 6})))
    assert finding is not None
    assert finding.evidence["review_concentration_hhi"] == 1.0


def test_review_concentration_no_fire_when_balanced() -> None:
    rule = registry().get("review_concentration")
    balanced = reviews_for({"alice": 4, "bob": 3, "carol": 3})
    assert evaluate_rule(rule, facts(reviews=balanced)) is None


def test_review_concentration_edge_below_min_n_is_suppressed() -> None:
    rule = registry().get("review_concentration")
    # HHI is 1.0 but n=4 < 5: suppressed, no finding.
    assert evaluate_rule(rule, facts(reviews=reviews_for({"alice": 4}))) is None


def latency_reviews(pr_count: int, delay_hours: int) -> tuple[list[PrFact], list[ReviewFact]]:
    prs: list[PrFact] = []
    reviews: list[ReviewFact] = []
    for number in range(1, pr_count + 1):
        created = AS_OF - timedelta(days=3)
        prs.append(
            PrFact(number=number, state="open", is_draft=False, created_at=created)
        )
        reviews.append(
            ReviewFact(number, "alice", created + timedelta(hours=delay_hours))
        )
    return prs, reviews


def test_review_latency_fires_above_48h() -> None:
    rule = registry().get("review_latency")
    prs, reviews = latency_reviews(5, 72)
    finding = evaluate_rule(rule, facts(prs=prs, reviews=reviews))
    assert finding is not None
    assert finding.evidence["review_latency_hours"] == 72.0


def test_review_latency_no_fire_when_fast() -> None:
    rule = registry().get("review_latency")
    prs, reviews = latency_reviews(5, 10)
    assert evaluate_rule(rule, facts(prs=prs, reviews=reviews)) is None


def test_review_latency_edge_exactly_48h_and_below_min_n_do_not_fire() -> None:
    rule = registry().get("review_latency")
    prs, reviews = latency_reviews(5, 48)
    assert evaluate_rule(rule, facts(prs=prs, reviews=reviews)) is None
    prs, reviews = latency_reviews(4, 72)
    assert evaluate_rule(rule, facts(prs=prs, reviews=reviews)) is None


def test_findings_contain_no_person_identifiers() -> None:
    rule = registry().get("review_concentration")
    finding = evaluate_rule(rule, facts(reviews=reviews_for({"alice": 6})))
    assert finding is not None
    payload = repr(finding.evidence) + repr(finding.metrics)
    assert "alice" not in payload
    assert finding.scope == "team"
