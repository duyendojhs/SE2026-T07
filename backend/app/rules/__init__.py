"""Deterministic YAML rule engine (ADR-004, FR-07)."""

from app.rules.engine import build_facts, evaluate_rule, evaluate_rules
from app.rules.loader import RuleValidationError, load_rule_file, load_rules_directory
from app.rules.models import Condition, RuleDefinition, RuleFinding, Suppression
from app.rules.registry import RuleRegistry
from app.rules.review_depth import (
    PrReviewDepthFact,
    evaluate_review_depth,
    evaluate_review_depths,
)

__all__ = [
    "Condition",
    "PrReviewDepthFact",
    "RuleDefinition",
    "RuleFinding",
    "RuleRegistry",
    "RuleValidationError",
    "Suppression",
    "build_facts",
    "evaluate_review_depth",
    "evaluate_review_depths",
    "evaluate_rule",
    "evaluate_rules",
    "load_rule_file",
    "load_rules_directory",
]
