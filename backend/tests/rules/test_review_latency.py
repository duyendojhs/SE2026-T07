from helpers import assert_finding_contract, facts, latency_facts, registry

from app.rules import evaluate_rule


def test_slow_review_latency_matches_with_evidence() -> None:
    rule = registry().get("review_latency")
    prs, reviews = latency_facts(6, 72)
    finding = evaluate_rule(rule, facts(prs=prs, reviews=reviews))
    assert finding is not None
    assert_finding_contract(finding, rule)
    assert finding.evidence == {
        "review_latency_hours": 72.0,
        "review_latency_hours.n": 6,
        "threshold_value": 48.0,
        "threshold_source": "default",
    }


def test_fast_latency_does_not_match() -> None:
    rule = registry().get("review_latency")
    prs, reviews = latency_facts(6, 10)
    assert evaluate_rule(rule, facts(prs=prs, reviews=reviews)) is None


def test_latency_boundary_sample_suppression_and_missing_observations() -> None:
    rule = registry().get("review_latency")
    prs, reviews = latency_facts(6, 48)
    assert evaluate_rule(rule, facts(prs=prs, reviews=reviews)) is None
    # Five PRs are a weak signal: suppressed even with a 72h median.
    prs, reviews = latency_facts(5, 72)
    assert evaluate_rule(rule, facts(prs=prs, reviews=reviews)) is None
    prs, _ = latency_facts(6, 72)
    assert evaluate_rule(rule, facts(prs=prs)) is None
    assert evaluate_rule(rule, {}) is None
