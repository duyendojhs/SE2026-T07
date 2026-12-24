from datetime import timedelta

from helpers import AS_OF, assert_finding_contract, facts, registry

from app.metrics import IssueFact
from app.rules import evaluate_rule


def issue(number: int, idle_days: int, *, state: str = "open") -> IssueFact:
    return IssueFact(
        number,
        state,
        AS_OF - timedelta(days=30),
        last_activity_at=AS_OF - timedelta(days=idle_days),
    )


def test_stale_issue_fires_with_count_and_threshold_evidence() -> None:
    rule = registry().get("stale_issue")
    finding = evaluate_rule(rule, facts(issues=[issue(1, 15)]))
    assert finding is not None
    assert_finding_contract(finding, rule)
    assert finding.evidence == {
        "stale_issue_count": 1.0,
        "stale_issue_count.n": 1,
        "stale_issue_count.meta.stale_after_days": 14,
        "threshold_value": 0.0,
        "threshold_source": "default",
    }


def test_stale_issue_does_not_fire_when_recent_closed_or_missing() -> None:
    rule = registry().get("stale_issue")
    assert evaluate_rule(rule, facts(issues=[issue(1, 0)])) is None
    assert evaluate_rule(rule, facts(issues=[issue(2, 30, state="closed")])) is None
    assert evaluate_rule(rule, {}) is None


def test_stale_issue_boundary_uses_inclusive_metric_cutoff() -> None:
    rule = registry().get("stale_issue")
    assert evaluate_rule(rule, facts(issues=[issue(1, 14)])) is not None
    assert evaluate_rule(rule, facts(issues=[issue(2, 13)])) is None
