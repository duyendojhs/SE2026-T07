from helpers import assert_finding_contract, facts, open_pr, registry

from app.rules import evaluate_rule


def test_wip_limit_fires_above_five_with_draft_evidence() -> None:
    rule = registry().get("wip_limit")
    prs = [open_pr(i, 0) for i in range(1, 7)]
    finding = evaluate_rule(rule, facts(prs=prs))
    assert finding is not None
    assert_finding_contract(finding, rule)
    assert finding.evidence == {
        "wip_count": 6.0,
        "wip_count.meta.draft_n": 0,
        "threshold_value": 5.0,
        "threshold_source": "default",
    }


def test_wip_limit_does_not_fire_below_or_at_five() -> None:
    rule = registry().get("wip_limit")
    assert evaluate_rule(rule, facts(prs=[open_pr(i, 0) for i in range(1, 5)])) is None
    assert evaluate_rule(rule, facts(prs=[open_pr(i, 0) for i in range(1, 6)])) is None


def test_wip_limit_excludes_drafts_and_missing_facts_do_not_fire() -> None:
    rule = registry().get("wip_limit")
    prs = [open_pr(i, 0, is_draft=i > 5) for i in range(1, 7)]
    assert evaluate_rule(rule, facts(prs=prs)) is None
    assert evaluate_rule(rule, {}) is None
