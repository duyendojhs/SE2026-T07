from datetime import timedelta

from helpers import AS_OF, assert_finding_contract, facts, open_pr, registry

from app.metrics import PrFact
from app.rules import evaluate_rule


def test_stale_pr_fires_with_complete_evidence() -> None:
    rule = registry().get("stale_pr")
    finding = evaluate_rule(rule, facts(prs=[open_pr(1, idle_days=20)]))
    assert finding is not None
    assert_finding_contract(finding, rule)
    assert finding.evidence == {
        "stale_pr_count": 1.0,
        "stale_pr_count.n": 1,
        "stale_pr_count.meta.stale_after_days": 14,
        "threshold_value": 0.0,
        "threshold_source": "default",
    }
    assert finding.metrics == {"stale_pr_count": 1.0}


def test_stale_pr_does_not_fire_for_recent_activity_or_missing_facts() -> None:
    rule = registry().get("stale_pr")
    assert evaluate_rule(rule, facts(prs=[open_pr(1, idle_days=1)])) is None
    closed = PrFact(
        number=2,
        state="closed",
        is_draft=False,
        created_at=AS_OF - timedelta(days=30),
        last_activity_at=AS_OF - timedelta(days=30),
    )
    assert evaluate_rule(rule, facts(prs=[closed])) is None
    assert evaluate_rule(rule, {}) is None


def test_stale_pr_fires_at_14_days_but_not_13() -> None:
    rule = registry().get("stale_pr")
    assert evaluate_rule(rule, facts(prs=[open_pr(1, idle_days=14)])) is not None
    assert evaluate_rule(rule, facts(prs=[open_pr(1, idle_days=13)])) is None
