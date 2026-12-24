from helpers import registry

from app.rules import evaluate_rules


def all_matching_facts() -> dict[str, object]:
    return {
        "stale_pr_count": 1.0,
        "stale_pr_count.n": 1,
        "stale_pr_count.meta.stale_after_days": 14,
        "stale_issue_count": 1.0,
        "stale_issue_count.n": 1,
        "stale_issue_count.meta.stale_after_days": 14,
        "wip_count": 6.0,
        "wip_count.meta.draft_n": 0,
        "review_concentration_hhi": 0.5,
        "review_concentration_hhi.n": 6,
        "review_concentration_hhi.meta.bot_reviews_excluded": 0,
        "review_latency_hours": 49.0,
        "review_latency_hours.n": 6,
        "pr_changed_lines": 400,
        "first_approval_minutes": 4.0,
        "review_comment_count": 0,
        "module_author_count": 1,
        "module_review_count": 0,
        "module_pr_count": 2,
    }


def all_non_matching_facts() -> dict[str, object]:
    facts = all_matching_facts()
    facts.update(
        {
            "stale_pr_count": 0.0,
            "stale_issue_count": 0.0,
            "wip_count": 5.0,
            "review_concentration_hhi": 0.49,
            "review_latency_hours": 48.0,
            "pr_changed_lines": 399,
            "module_author_count": 2,
        }
    )
    return facts


def test_complete_shipped_rule_findings_are_repeatable_and_sorted() -> None:
    rules = registry().list()
    facts = all_matching_facts()
    first = [finding.to_dict() for finding in evaluate_rules(rules, facts, "backend")]
    second = [finding.to_dict() for finding in evaluate_rules(rules, facts, "backend")]
    reversed_input = [
        finding.to_dict() for finding in evaluate_rules(list(reversed(rules)), facts, "backend")
    ]

    assert len(rules) == 7
    assert len(first) == 7
    assert first == second == reversed_input
    assert [item["rule_id"] for item in first] == [
        "wip_limit",
        "stale_pr",
        "review_latency",
        "module_coverage_risk",
        "review_concentration",
        "review_too_fast",
        "stale_issue",
    ]
    for item in first:
        assert item["evidence"]
        assert item["evidence"].get("threshold_source") in {None, "default"}
        assert item["priority_score"] > 0
        assert item["dedupe_key"].startswith(f"{item['rule_id']}@v{item['rule_version']}:")
        assert item["scope"] in {"team", "module"}
        assert not {"author_login", "reviewer_login", "email", "person_score", "rank"}.intersection(
            item
        )


def test_complete_non_matching_rule_evaluation_is_repeatably_empty() -> None:
    rules = registry().list()
    facts = all_non_matching_facts()
    assert evaluate_rules(rules, facts, "backend") == []
    assert evaluate_rules(rules, facts, "backend") == []
