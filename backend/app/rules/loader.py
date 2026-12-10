"""YAML loader for rule definitions (ADR-004). Invalid input fails fast."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from app.rules.models import RuleDefinition


class RuleValidationError(ValueError):
    """Raised when a rule file is not valid YAML or fails schema validation."""


def parse_rule(data: Any, source: str = "<rule>") -> RuleDefinition:
    if not isinstance(data, dict):
        raise RuleValidationError(f"{source}: rule must be a mapping")
    try:
        return RuleDefinition.model_validate(data)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise RuleValidationError(f"{source}: invalid rule: {details}") from exc


def load_rule_file(path: Path) -> RuleDefinition:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuleValidationError(f"{path}: cannot read file: {exc}") from exc
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise RuleValidationError(f"{path}: invalid YAML: {exc}") from exc
    return parse_rule(data, source=str(path))


def load_rules_directory(path: Path) -> list[RuleDefinition]:
    if not path.is_dir():
        raise RuleValidationError(f"{path}: rules path is not a directory")
    files = sorted([*path.glob("*.yaml"), *path.glob("*.yml")])
    return [load_rule_file(file_path) for file_path in files]
