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


def evaluate_condition(condition: Condition, facts: Mapping[str, Any]) -> bool:
    if condition.all is not None:
        return all(evaluate_condition(child, facts) for child in condition.all)
    if condition.any is not None:
        return any(evaluate_condition(child, facts) for child in condition.any)
    if condition.not_ is not None:
        return not evaluate_condition(condition.not_, facts)
    if condition.field is None or condition.op is None:
        return False
    actual = resolve_field(facts, condition.field)
    if actual is MISSING or actual is None:
        return False
    return _compare(actual, condition.op, condition.value)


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


def priority_score(rule: RuleDefinition) -> float:
    score = SEVERITY_BASE_SCORE[rule.severity] + CONFIDENCE_BONUS[rule.confidence]
    return min(100.0, max(0.0, score))


def evaluate_rule(
    rule: RuleDefinition,
    facts: Mapping[str, Any],
    scope_entity: str | None = None,
) -> RuleFinding | None:
    """Return a finding when the rule fires, else None.

    A rule fires only when: not suppressed, the `when` condition holds,
    and every mandatory evidence field resolves in facts.
    """
    if _is_suppressed(rule, facts):
        return None
    if not evaluate_condition(rule.when, facts):
        return None
    evidence: dict[str, Any] = {}
    for path in rule.evidence:
        value = resolve_field(facts, path)
        if value is MISSING:
            return None
        evidence[path] = value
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
        priority_score=priority_score(rule),
        evidence=evidence,
        metrics=metrics,
        falsification=rule.falsification,
        dedupe_key=dedupe_key,
    )


def evaluate_rules(
    rules: Sequence[RuleDefinition],
    facts: Mapping[str, Any],
    scope_entity: str | None = None,
) -> list[RuleFinding]:
    findings = [
        finding
        for rule in rules
        if (finding := evaluate_rule(rule, facts, scope_entity=scope_entity)) is not None
    ]
    return sorted(findings, key=lambda f: (-f.priority_score, f.rule_id, f.rule_version))
