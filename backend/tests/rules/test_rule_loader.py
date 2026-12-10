"""Offline loader and registry tests (issue #40 PR A)."""

from pathlib import Path

import pytest

from app.rules import (
    RuleRegistry,
    RuleValidationError,
    load_rule_file,
    load_rules_directory,
)
from app.rules.loader import parse_rule as parse_rule_direct

VALID_RULE = """
id: stale_pr
version: 1
title: Stale pull requests
severity: warning
scope: team
when:
  all:
    - field: stale_pr_count
      op: ">"
      value: 0
evidence:
  - stale_pr_count
action: Review stale pull requests.
confidence: high
falsification: stale_pr_count is 0.
"""


def write_rule(tmp_path: Path, body: str = VALID_RULE) -> Path:
    path = tmp_path / "stale_pr.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_valid_rule_loads(tmp_path: Path) -> None:
    rule = load_rule_file(write_rule(tmp_path))
    assert rule.id == "stale_pr"
    assert rule.version == 1
    assert rule.when.all is not None
    assert rule.when.all[0].field == "stale_pr_count"


def test_invalid_yaml_rejected_with_clear_error(tmp_path: Path) -> None:
    path = write_rule(tmp_path, "id: [unclosed\n")
    with pytest.raises(RuleValidationError, match="invalid YAML"):
        load_rule_file(path)


def test_schema_violation_rejected_with_field_detail(tmp_path: Path) -> None:
    body = VALID_RULE.replace("severity: warning", "severity: urgent")
    with pytest.raises(RuleValidationError, match="severity"):
        load_rule_file(write_rule(tmp_path, body))


def test_missing_required_field_rejected() -> None:
    with pytest.raises(RuleValidationError, match="evidence"):
        parse_rule_direct({"id": "x", "version": 1})


def test_unknown_field_rejected() -> None:
    data = load_rule_file_data()
    data["unexpected"] = True
    with pytest.raises(RuleValidationError, match="unexpected"):
        parse_rule_direct(data)


def load_rule_file_data() -> dict[str, object]:
    import yaml

    loaded: dict[str, object] = yaml.safe_load(VALID_RULE)  # type: ignore[assignment]
    return loaded


def test_mixed_leaf_and_combinator_rejected() -> None:
    data = load_rule_file_data()
    data["when"] = {
        "field": "wip_count",
        "op": ">",
        "value": 5,
        "all": [{"field": "wip_count", "op": ">", "value": 1}],
    }
    with pytest.raises(RuleValidationError, match="mixes"):
        parse_rule_direct(data)


def test_empty_all_rejected() -> None:
    data = load_rule_file_data()
    data["when"] = {"all": []}
    with pytest.raises(RuleValidationError, match="at least one"):
        parse_rule_direct(data)


def test_registry_resolves_latest_version() -> None:
    v1 = parse_rule_direct(load_rule_file_data())
    data_v2 = load_rule_file_data()
    data_v2["version"] = 2
    v2 = parse_rule_direct(data_v2)
    registry = RuleRegistry([v1, v2])
    assert registry.get("stale_pr").version == 2
    assert registry.get("stale_pr", version=1).version == 1
    assert [rule.version for rule in registry.list("stale_pr")] == [1, 2]


def test_registry_rejects_duplicate_id_version() -> None:
    rule = parse_rule_direct(load_rule_file_data())
    registry = RuleRegistry([rule])
    with pytest.raises(ValueError, match="duplicate rule"):
        registry.register(rule)


def test_registry_missing_rule_raises() -> None:
    with pytest.raises(KeyError, match="not found"):
        RuleRegistry().get("missing")


def test_load_directory_sorted(tmp_path: Path) -> None:
    write_rule(tmp_path)
    second = tmp_path / "wip.yaml"
    second.write_text(VALID_RULE.replace("stale_pr", "wip").replace("stale_pr_count", "wip_count"))
    rules = load_rules_directory(tmp_path)
    assert [rule.id for rule in rules] == ["stale_pr", "wip"]
