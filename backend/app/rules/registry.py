"""Rule registry keyed by rule id and version (ADR-004)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from app.rules.loader import load_rules_directory
from app.rules.models import RuleDefinition


class RuleRegistry:
    def __init__(self, rules: Iterable[RuleDefinition] = ()) -> None:
        self._rules: dict[tuple[str, int], RuleDefinition] = {}
        for rule in rules:
            self.register(rule)

    def register(self, rule: RuleDefinition) -> None:
        key = (rule.id, rule.version)
        if key in self._rules:
            raise ValueError(f"duplicate rule {rule.id}@v{rule.version}")
        self._rules[key] = rule

    def get(self, rule_id: str, version: int | None = None) -> RuleDefinition:
        if version is not None:
            key = (rule_id, version)
            if key not in self._rules:
                raise KeyError(f"rule {rule_id}@v{version} not found")
            return self._rules[key]
        candidates = [rule for (rid, _), rule in self._rules.items() if rid == rule_id]
        if not candidates:
            raise KeyError(f"rule {rule_id} not found")
        return max(candidates, key=lambda rule: rule.version)

    def list(self, rule_id: str | None = None) -> list[RuleDefinition]:
        rules = [
            rule
            for (rid, _), rule in sorted(self._rules.items())
            if rule_id is None or rid == rule_id
        ]
        return sorted(rules, key=lambda rule: (rule.id, rule.version))

    def __len__(self) -> int:
        return len(self._rules)

    def __contains__(self, key: tuple[str, int]) -> bool:
        return key in self._rules

    @classmethod
    def from_directory(cls, path: Path) -> RuleRegistry:
        return cls(load_rules_directory(path))

    @classmethod
    def from_rules(cls, rules: Sequence[RuleDefinition]) -> RuleRegistry:
        return cls(rules)
