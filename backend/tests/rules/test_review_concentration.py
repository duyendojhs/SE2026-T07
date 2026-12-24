from helpers import AS_OF, assert_finding_contract, facts, registry, reviews_for

from app.metrics import ReviewFact
from app.rules import evaluate_rule


def test_concentrated_reviews_match_with_anonymous_evidence() -> None:
    rule = registry().get("review_concentration")
    finding = evaluate_rule(rule, facts(reviews=reviews_for({"synthetic-a": 6})))
    assert finding is not None
    assert_finding_contract(finding, rule)
    assert finding.evidence == {
        "review_concentration_hhi": 1.0,
        "review_concentration_hhi.n": 6,
        "review_concentration_hhi.meta.bot_reviews_excluded": 0,
        "threshold_value": 0.5,
        "threshold_source": "default",
    }
    assert "synthetic-a" not in repr(finding.to_dict())


def test_balanced_or_below_threshold_reviews_do_not_match() -> None:
    rule = registry().get("review_concentration")
    assert evaluate_rule(rule, facts(reviews=reviews_for({"a": 4, "b": 3, "c": 3}))) is None
    assert evaluate_rule(rule, facts(reviews=reviews_for({"a": 3, "b": 2, "c": 1}))) is None


def test_hhi_boundary_matches_but_small_or_missing_sample_is_suppressed() -> None:
    rule = registry().get("review_concentration")
    boundary_reviews = reviews_for({"a": 3, "b": 3})
    boundary_reviews.append(ReviewFact(99, "dependabot[bot]", AS_OF))
    boundary = evaluate_rule(rule, facts(reviews=boundary_reviews))
    assert boundary is not None
    assert boundary.evidence["review_concentration_hhi"] == 0.5
    assert boundary.evidence["review_concentration_hhi.meta.bot_reviews_excluded"] == 1
    assert boundary.evidence["review_concentration_hhi.n"] == 6
    just_below = evaluate_rule(
        rule,
        {
            "review_concentration_hhi": 0.499,
            "review_concentration_hhi.n": 5,
            "review_concentration_hhi.meta.bot_reviews_excluded": 0,
        },
    )
    assert just_below is None
    assert evaluate_rule(rule, facts(reviews=reviews_for({"a": 5}))) is None
    assert evaluate_rule(rule, facts(reviews=reviews_for({"a": 4}))) is None
    assert evaluate_rule(rule, facts()) is None
