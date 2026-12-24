"""Deterministic rule evaluator (ADR-004, issue #40).

The evaluator receives a flat facts mapping and never touches the DB.
Same facts, same rule version: identical findings, identical
`priority_score`. The LLM never ranks findings (D-07).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.metrics.service import MetricResult
from app.rules.models import (
    CONFIDENCE_BONUS,
    SEVERITY_BASE_SCORE,
    Condition,
    RuleDefinition,
    RuleFinding,
)

MISSING = object()


def resolve_field(facts: Mapping[str, Any], path: str) -> Any:
    """Resolve a flat key first, then a dotted path. Returns MISSING when absent."""
    if path in facts:
        return facts[path]
    current: Any = facts
    for segment in path.split("."):
        if isinstance(current, Mapping) and segment in current:
            current = current[segment]
        else:
            return MISSING
    return current


def build_facts(results: Sequence[MetricResult]) -> dict[str, Any]:
    """Flatten metric results into the facts mapping rules evaluate against."""
    facts: dict[str, Any] = {}
    for result in results:
        facts[result.key] = result.value
        facts[f"{result.key}.n"] = result.n
        facts[f"{result.key}.weak_signal"] = result.weak_signal
        for meta_key, meta_value in result.meta.items():
            facts[f"{result.key}.meta.{meta_key}"] = meta_value
    return facts


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _compare(actual: Any, op: str, expected: Any) -> bool:
    if op == "==":
        return bool(actual == expected)
    if op == "!=":
        return bool(actual != expected)
    if not (_is_number(actual) and _is_number(expected)):
        return False
    if op == ">":
        return bool(actual > expected)
    if op == ">=":
        return bool(actual >= expected)
    if op == "<":
        return bool(actual < expected)
    if op == "<=":
        return bool(actual <= expected)
    return False


def _resolve_threshold(
    condition: Condition,
    threshold_overrides: Mapping[str, float] | None,
) -> tuple[Any, str]:
    expected = condition.value
    if (
        threshold_overrides is not None
        and condition.field is not None
        and condition.field in threshold_overrides
        and condition.op in {">", ">=", "<", "<="}
        and _is_number(threshold_overrides[condition.field])
    ):
        return threshold_overrides[condition.field], "agreement"
    return expected, "default"


def evaluate_condition(
    condition: Condition,
    facts: Mapping[str, Any],
    threshold_overrides: Mapping[str, float] | None = None,
) -> bool:
    if condition.all is not None:
        return all(evaluate_condition(child, facts, threshold_overrides) for child in condition.all)
    if condition.any is not None:
        return any(evaluate_condition(child, facts, threshold_overrides) for child in condition.any)
    if condition.not_ is not None:
        return not evaluate_condition(condition.not_, facts, threshold_overrides)
    if condition.field is None or condition.op is None:
        return False
    actual = resolve_field(facts, condition.field)
    if actual is MISSING or actual is None:
        return False
    expected, _source = _resolve_threshold(condition, threshold_overrides)
    return _compare(actual, condition.op, expected)


def _primary_numeric_condition(
    condition: Condition,
    facts: Mapping[str, Any],
    threshold_overrides: Mapping[str, float] | None = None,
) -> tuple[str, float, float, str, str] | None:
    if condition.all is not None:
        for child in condition.all:
            found = _primary_numeric_condition(child, facts, threshold_overrides)
            if found is not None:
                return found
        return None
    if condition.any is not None:
        for child in condition.any:
            if evaluate_condition(child, facts, threshold_overrides):
                found = _primary_numeric_condition(child, facts, threshold_overrides)
                if found is not None:
                    return found
        return None
    if condition.not_ is not None:
        return None
    if condition.field is None or condition.op not in {">", ">=", "<", "<="}:
        return None
    actual = resolve_field(facts, condition.field)
    if actual is MISSING or not _is_number(actual):
        return None
    expected, source = _resolve_threshold(condition, threshold_overrides)
    if not _is_number(expected):
        return None
    return (condition.field, float(actual), float(expected), condition.op, source)


def _referenced_fields(condition: Condition) -> set[str]:
    fields: set[str] = set()
    if condition.field is not None:
        fields.add(condition.field)
    for child in condition.all or []:
        fields.update(_referenced_fields(child))
    for child in condition.any or []:
        fields.update(_referenced_fields(child))
    if condition.not_ is not None:
        fields.update(_referenced_fields(condition.not_))
    return fields


def _is_suppressed(rule: RuleDefinition, facts: Mapping[str, Any]) -> bool:
    if rule.suppression is None:
        return False
    actual = resolve_field(facts, rule.suppression.field)
    if actual is MISSING or not _is_number(actual):
        return True
    return bool(actual < rule.suppression.min_value)


def _excess_bonus(
    rule: RuleDefinition,
    facts: Mapping[str, Any] | None,
    threshold_overrides: Mapping[str, float] | None,
) -> float:
    if facts is None:
        return 0.0
    matched = _primary_numeric_condition(rule.when, facts, threshold_overrides)
    if matched is None:
        return 0.0
    _field, actual, threshold, op, _source = matched
    if op not in {">", ">="}:
        return 0.0
    if threshold > 0:
        ratio = (actual / threshold) - 1.0
        if ratio <= 0:
            return 0.0
        return min(15.0, round(ratio * 10.0, 1))
    if threshold == 0 and actual > 0:
        return min(15.0, round(actual, 1))
    return 0.0


def priority_score(
    rule: RuleDefinition,
    facts: Mapping[str, Any] | None = None,
    threshold_overrides: Mapping[str, float] | None = None,
) -> float:
    base = SEVERITY_BASE_SCORE[rule.severity] + CONFIDENCE_BONUS[rule.confidence]
    bonus = _excess_bonus(rule, facts, threshold_overrides)
    return min(100.0, max(0.0, round(base + bonus, 1)))


def evaluate_rule(
    rule: RuleDefinition,
    facts: Mapping[str, Any],
    scope_entity: str | None = None,
    *,
    threshold_overrides: Mapping[str, float] | None = None,
) -> RuleFinding | None:
    """Return a finding when the rule fires, else None.

    A rule fires only when: not suppressed, the `when` condition holds,
    and every mandatory evidence field resolves in facts.
    """
    if _is_suppressed(rule, facts):
        return None
    if not evaluate_condition(rule.when, facts, threshold_overrides=threshold_overrides):
        return None
    evidence: dict[str, Any] = {}
    for path in rule.evidence:
        value = resolve_field(facts, path)
        if value is MISSING:
            return None
        evidence[path] = value
    matched = _primary_numeric_condition(rule.when, facts, threshold_overrides)
    if matched is not None:
        _field, _actual, threshold, _op, source = matched
        evidence["threshold_value"] = threshold
        evidence["threshold_source"] = source
    metrics: dict[str, Any] = {}
    for path in sorted(_referenced_fields(rule.when)):
        value = resolve_field(facts, path)
        if value is not MISSING:
            metrics[path] = value
    dedupe_key = f"{rule.id}@v{rule.version}:{rule.scope}"
    if scope_entity:
        dedupe_key = f"{dedupe_key}:{scope_entity}"
    return RuleFinding(
        rule_id=rule.id,
        rule_version=rule.version,
        title=rule.title,
        severity=rule.severity,
        scope=rule.scope,
        confidence=rule.confidence,
        action=rule.action,
        priority_score=priority_score(rule, facts=facts, threshold_overrides=threshold_overrides),
        evidence=evidence,
        metrics=metrics,
        falsification=rule.falsification,
        dedupe_key=dedupe_key,
    )


def evaluate_rules(
    rules: Sequence[RuleDefinition],
    facts: Mapping[str, Any],
    scope_entity: str | None = None,
    *,
    threshold_overrides: Mapping[str, float] | None = None,
) -> list[RuleFinding]:
    findings = [
        finding
        for rule in rules
        if (
            finding := evaluate_rule(
                rule,
                facts,
                scope_entity=scope_entity,
                threshold_overrides=threshold_overrides,
            )
        )
        is not None
    ]
    return sorted(findings, key=lambda f: (-f.priority_score, f.rule_id, f.rule_version))
