"""Rule YAML schema and finding output (ADR-004, issue #40).

Rules are data. The schema is strict: unknown fields are rejected so a
typo cannot silently disable a condition.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Severity = Literal["critical", "high", "warning", "medium", "low", "info"]
Confidence = Literal["high", "medium", "low"]
Scope = Literal["team", "module"]
Operator = Literal[">", ">=", "<", "<=", "==", "!="]

SEVERITY_BASE_SCORE: dict[str, float] = {
    "critical": 100.0,
    "high": 80.0,
    "warning": 60.0,
    "medium": 50.0,
    "low": 30.0,
    "info": 10.0,
}
CONFIDENCE_BONUS: dict[str, float] = {"high": 10.0, "medium": 5.0, "low": 0.0}


class Condition(BaseModel):
    """One node of the `when` tree: a leaf comparison or all/any/not."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    field: str | None = Field(default=None, min_length=1)
    op: Operator | None = None
    value: float | str | bool | None = None
    all: list[Condition] | None = None
    any: list[Condition] | None = None
    not_: Condition | None = Field(default=None, alias="not")

    @model_validator(mode="after")
    def exactly_one_form(self) -> Condition:
        leaf = self.field is not None or self.op is not None or self.value is not None
        combinators = [self.all is not None, self.any is not None, self.not_ is not None]
        if leaf and any(combinators):
            raise ValueError("condition mixes leaf fields with all/any/not")
        if sum(combinators) > 1:
            raise ValueError("condition sets more than one of all/any/not")
        if leaf:
            if self.field is None or self.op is None or self.value is None:
                raise ValueError("leaf condition requires field, op, and value")
        elif not any(combinators):
            raise ValueError("condition requires field/op/value or one of all/any/not")
        if self.all is not None and len(self.all) == 0:
            raise ValueError("all requires at least one child condition")
        if self.any is not None and len(self.any) == 0:
            raise ValueError("any requires at least one child condition")
        return self


class Suppression(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1)
    min_value: float


class RuleDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=300)
    severity: Severity
    scope: Scope
    when: Condition
    evidence: list[str] = Field(min_length=1)
    action: str = Field(min_length=1, max_length=500)
    confidence: Confidence
    suppression: Suppression | None = None
    falsification: str = Field(min_length=1, max_length=500)


@dataclass(frozen=True)
class RuleFinding:
    rule_id: str
    rule_version: int
    title: str
    severity: str
    scope: str
    confidence: str
    action: str
    priority_score: float
    evidence: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    falsification: str = ""
    dedupe_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "rule_version": self.rule_version,
            "title": self.title,
            "severity": self.severity,
            "scope": self.scope,
            "confidence": self.confidence,
            "action": self.action,
            "priority_score": self.priority_score,
            "evidence": dict(self.evidence),
            "metrics": dict(self.metrics),
            "falsification": self.falsification,
            "dedupe_key": self.dedupe_key,
        }
