"""Offline evaluator tests (issue #40 PR B)."""

from datetime import UTC, datetime, timedelta

from app.metrics import PrFact, stale_pr_count
from app.rules import RuleDefinition, build_facts, evaluate_rule, evaluate_rules
from app.rules.loader import parse_rule

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def make_rule(**overrides: object) -> RuleDefinition:
    data: dict[str, object] = {
        "id": "stale_pr",
        "version": 1,
        "title": "Stale pull requests",
        "severity": "warning",
        "scope": "team",
        "when": {"field": "stale_pr_count", "op": ">", "value": 0},
        "evidence": ["stale_pr_count"],
        "action": "Review stale pull requests.",
        "confidence": "high",
        "falsification": "stale_pr_count is 0.",
    }
    data.update(overrides)
    return parse_rule(data)


def test_matching_facts_produce_finding() -> None:
    finding = evaluate_rule(make_rule(), {"stale_pr_count": 3})
    assert finding is not None
    assert finding.rule_id == "stale_pr"
    assert finding.rule_version == 1
    assert finding.severity == "warning"
    assert finding.confidence == "high"
    assert finding.evidence == {
        "stale_pr_count": 3,
        "threshold_value": 0.0,
        "threshold_source": "default",
    }
    assert finding.dedupe_key == "stale_pr@v1:team"


def test_non_matching_facts_produce_no_finding() -> None:
    assert evaluate_rule(make_rule(), {"stale_pr_count": 0}) is None


def test_missing_fact_field_does_not_fire() -> None:
    assert evaluate_rule(make_rule(), {}) is None
    assert evaluate_rule(make_rule(), {"stale_pr_count": None}) is None


def test_missing_evidence_field_does_not_fire() -> None:
    rule = make_rule(evidence=["stale_pr_count", "wip_count"])
    assert evaluate_rule(rule, {"stale_pr_count": 3}) is None


def test_all_any_not_semantics() -> None:
    facts = {"a": 5, "b": 1, "c": 0}
    all_rule = make_rule(
        when={
            "all": [
                {"field": "a", "op": ">", "value": 3},
                {"field": "b", "op": ">", "value": 0},
            ]
        },
        evidence=["a"],
    )
    assert evaluate_rule(all_rule, facts) is not None
    any_rule = make_rule(
        when={
            "any": [
                {"field": "b", "op": ">", "value": 10},
                {"field": "c", "op": ">", "value": 0},
            ]
        },
        evidence=["b"],
    )
    assert evaluate_rule(any_rule, facts) is None
    not_rule = make_rule(
        when={"not": {"field": "c", "op": ">", "value": 0}},
        evidence=["a"],
    )
    assert evaluate_rule(not_rule, facts) is not None


def test_suppression_blocks_below_min_n() -> None:
    rule = make_rule(
        when={"field": "stale_pr_count.n", "op": ">=", "value": 5},
        evidence=["stale_pr_count.n"],
        suppression={"field": "stale_pr_count.n", "min_value": 5},
    )
    assert evaluate_rule(rule, {"stale_pr_count.n": 3}) is None
    assert evaluate_rule(rule, {"stale_pr_count.n": 7}) is not None
    assert evaluate_rule(rule, {}) is None


def test_priority_score_is_deterministic() -> None:
    rule = make_rule()
    first = evaluate_rule(rule, {"stale_pr_count": 2})
    second = evaluate_rule(rule, {"stale_pr_count": 2})
    assert first is not None and second is not None
    assert first.priority_score == second.priority_score == 72.0
    assert first.to_dict() == second.to_dict()


def test_threshold_override_and_magnitude_priority_score() -> None:
    from app.rules.engine import priority_score

    rule = make_rule(
        id="wip_limit",
        severity="high",
        confidence="medium",
        when={"field": "wip_count", "op": ">", "value": 5},
        evidence=["wip_count"],
        falsification="wip_count <= 5.",
    )
    # Backward-compatible call with just rule returns base score.
    assert priority_score(rule) == 85.0
    # Default threshold does not fire at 4.
    assert evaluate_rule(rule, {"wip_count": 4}) is None
    # Agreement override lowers threshold to 2 -> fires with excess bonus.
    finding = evaluate_rule(rule, {"wip_count": 4}, threshold_overrides={"wip_count": 2.0})
    assert finding is not None
    assert finding.evidence["threshold_value"] == 2.0
    assert finding.evidence["threshold_source"] == "agreement"
    assert finding.priority_score == 95.0
    # Total score is capped at 100.0 even for extreme excess.
    extreme = evaluate_rule(rule, {"wip_count": 100}, threshold_overrides={"wip_count": 2.0})
    assert extreme is not None
    assert extreme.priority_score == 100.0
    # Zero-threshold rule caps excess bonus at +15.0.
    stale_rule = make_rule(severity="medium", confidence="low")
    stale = evaluate_rule(stale_rule, {"stale_pr_count": 50})
    assert stale is not None
    assert stale.priority_score == 65.0
    # Same facts + same overrides are bit-for-bit identical.
    again = evaluate_rule(rule, {"wip_count": 4}, threshold_overrides={"wip_count": 2.0})
    assert again is not None
    assert again.priority_score == finding.priority_score
    assert again.to_dict() == finding.to_dict()


def test_evaluate_rules_sorted_by_priority_then_id() -> None:
    low = make_rule(id="a_low", severity="low", confidence="low")
    high = make_rule(id="z_high", severity="critical", confidence="high")
    findings = evaluate_rules([low, high], {"stale_pr_count": 1})
    assert [f.rule_id for f in findings] == ["z_high", "a_low"]


def test_module_scope_entity_in_dedupe_key() -> None:
    rule = make_rule(scope="module")
    finding = evaluate_rule(rule, {"stale_pr_count": 1}, scope_entity="backend")
    assert finding is not None
    assert finding.dedupe_key == "stale_pr@v1:module:backend"


def test_build_facts_from_metrics_snapshot() -> None:
    stale_pr = PrFact(
        number=1,
        state="open",
        is_draft=False,
        created_at=AS_OF - timedelta(days=30),
        last_activity_at=AS_OF - timedelta(days=20),
    )
    facts = build_facts([stale_pr_count([stale_pr], AS_OF)])
    assert facts["stale_pr_count"] == 1.0
    assert facts["stale_pr_count.n"] == 1
    finding = evaluate_rule(make_rule(), facts)
    assert finding is not None
    assert finding.evidence == {
        "stale_pr_count": 1.0,
        "threshold_value": 0.0,
        "threshold_source": "default",
    }
