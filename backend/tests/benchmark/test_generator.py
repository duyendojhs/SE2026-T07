from __future__ import annotations

import ast
import hashlib
import json
import socket
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from app.benchmark.generator import (
    ARCHETYPES,
    EDGE_TYPES,
    EXPECTED_TEAM_COUNT,
    MASTER_SEED,
    _generate_team,
    _reject_forbidden,
    build_artifacts,
    validate_artifacts,
    write_dataset,
)


def test_composition_and_scenario_labels() -> None:
    artifacts = build_artifacts()
    validate_artifacts(artifacts)
    manifest = json.loads(artifacts["manifest.json"])
    teams = [json.loads(line) for line in artifacts["teams.jsonl"].splitlines()]
    truths = [json.loads(line) for line in artifacts["ground_truth.jsonl"].splitlines()]
    assert len(teams) == EXPECTED_TEAM_COUNT
    assert Counter(
        row["archetype"] for row in manifest["team_entries"] if row["edge_type"] is None
    ) == Counter({name: 8 for name, _ in ARCHETYPES})
    assert Counter(
        row["edge_type"] for row in manifest["team_entries"] if row["edge_type"]
    ) == Counter({name: 1 for name in EDGE_TYPES})
    assert len({team["team_id"] for team in teams}) == EXPECTED_TEAM_COUNT
    labels = [label for truth in truths for label in truth["labels"]]
    for rule in (
        "stale_pr",
        "stale_issue",
        "wip_limit",
        "review_concentration",
        "review_latency",
        "review_too_fast",
        "module_coverage_risk",
    ):
        outcomes = {label["label"] for label in labels if label["rule_id"] == rule}
        assert "positive" in outcomes and "negative" in outcomes
    assert any(
        label["label"] == "unobservable" and label["rule_id"] == "review_latency"
        for label in labels
    )
    assert manifest["ground_truth_approval_status"] == "proposed_pending_human_review"
    assert manifest["rule_compatibility"] == {
        "module_coverage_risk": 1,
        "review_concentration": 2,
        "review_latency": 2,
        "review_too_fast": 1,
        "stale_issue": 1,
        "stale_pr": 1,
        "wip_limit": 1,
    }

    labels_by_team = {truth["team_id"]: truth["labels"] for truth in truths}

    def team_label(team_id: str, rule_id: str) -> str:
        return next(
            label["label"]
            for label in labels_by_team[team_id]
            if label["rule_id"] == rule_id and label["evaluation_unit"] == "team"
        )

    assert team_label("team-024", "wip_limit") == "negative"
    assert team_label("team-032", "review_latency") == "negative"
    team_048 = next(team for team in teams if team["team_id"] == "team-048")
    team_048_pr_labels = [
        label for label in labels_by_team["team-048"] if label["rule_id"] == "review_too_fast"
    ]
    assert len(team_048_pr_labels) == len(team_048["pull_requests"])
    assert all(label["label"] == "negative" for label in team_048_pr_labels)
    near_boundary_pr = next(
        pr for pr in team_048["pull_requests"] if pr["additions"] + pr["deletions"] == 399
    )
    assert any(
        label["unit_id"] == near_boundary_pr["id"] and label["label"] == "negative"
        for label in team_048_pr_labels
    )

    manifest_by_team = {entry["team_id"]: entry for entry in manifest["team_entries"]}
    assert [
        anomaly["type"]
        for anomaly in manifest_by_team["edge-057"]["injected_anomalies"]
        if anomaly["type"] in manifest["rule_compatibility"]
    ] == ["stale_pr"]
    assert team_label("edge-057", "review_latency") == "negative"
    assert team_label("edge-058", "review_latency") == "unobservable"
    assert team_label("edge-058", "review_concentration") == "unobservable"
    assert team_label("edge-061", "review_latency") == "negative"
    assert team_label("edge-061", "stale_pr") == "negative"
    assert team_label("edge-062", "wip_limit") == "positive"
    assert team_label("edge-063", "review_latency") == "positive"
    assert team_label("edge-064", "review_concentration") == "positive"
    assert team_label("edge-065", "wip_limit") == "negative"


def test_same_seed_bytes_and_different_seed_variation(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    changed = tmp_path / "changed"
    backend = Path(__file__).parents[2]
    for output in (first, second):
        subprocess.run(
            [
                sys.executable,
                "-m",
                "app.benchmark.generator",
                "--seed",
                str(MASTER_SEED),
                "--output",
                str(output),
            ],
            check=True,
            cwd=backend,
            capture_output=True,
            text=True,
        )
    write_dataset(changed, MASTER_SEED + 1)
    first_files = sorted(path.name for path in first.iterdir())
    assert first_files == sorted(path.name for path in second.iterdir())
    assert all((first / name).read_bytes() == (second / name).read_bytes() for name in first_files)
    assert (first / "teams.jsonl").read_bytes() != (changed / "teams.jsonl").read_bytes()
    manifest = json.loads((first / "manifest.json").read_bytes())
    for name, item in manifest["files"].items():
        assert hashlib.sha256((first / name).read_bytes()).hexdigest() == item["sha256"]


def test_references_tenants_lifecycle_and_metadata_only() -> None:
    teams = [json.loads(line) for line in build_artifacts()["teams.jsonl"].splitlines()]
    for team in teams:
        tenant = team["tenant"]["id"]
        pr_ids = {row["id"] for row in team["pull_requests"]}
        members = {row["id"] for row in team["members"]}
        assert all(
            row["tenant_id"] == tenant
            for group in (
                team["members"],
                team["consents"],
                team["issues"],
                team["pull_requests"],
                team["reviews"],
                team["commits"],
                team["comments"],
                team["pr_files"],
            )
            for row in group
        )
        assert all(row["pr_id"] in pr_ids for row in team["reviews"] + team["pr_files"])
        assert all(row["member_id"] in members for row in team["consents"])
        assert all(
            row["merged_at"] is None or row["merged_at"] >= row["created_at"]
            for row in team["pull_requests"]
        )
        assert all(
            "body" not in row and "patch" not in row and "diff" not in row
            for row in team["comments"] + team["commits"]
        )
        assert all(row["login"].startswith("synthetic-") for row in team["members"])
    bot_team = teams[58]
    bot = next(row for row in bot_team["members"] if row["login"].endswith("[bot]"))
    assert all(row["member_id"] != bot["id"] for row in bot_team["consents"])


def test_ground_truth_independent_of_rule_engine() -> None:
    path = Path(__file__).parents[2] / "app" / "benchmark" / "generator.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported.update(
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    )
    assert not any(name.startswith(("app.rules", "app.metrics")) for name in imported)
    source = path.read_text(encoding="utf-8")
    assert "evaluate_rule" not in source and "evaluate_rules" not in source


@pytest.mark.parametrize(
    "mutation,expected",
    [
        ("team_count", f"exactly {EXPECTED_TEAM_COUNT}"),
        ("duplicate_id", "duplicate entity id"),
        ("foreign_tenant", "tenant mismatch"),
        ("corrupt_file", "file integrity mismatch"),
        ("manifest_hash", "dataset hash mismatch"),
        ("forbidden_key", "forbidden privacy field"),
        ("missing_label", "scenario label mismatch"),
    ],
)
def test_validation_negative_controls(mutation: str, expected: str) -> None:
    artifacts = build_artifacts()
    if mutation == "corrupt_file":
        artifacts["teams.jsonl"] += b"{}\n"
    elif mutation == "forbidden_key":
        with pytest.raises(ValueError, match=expected):
            _reject_forbidden({"comment_body": "private"})
        return
    elif mutation == "manifest_hash":
        manifest = json.loads(artifacts["manifest.json"])
        manifest["dataset_sha256"] = "0" * 64
        artifacts["manifest.json"] = (
            json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
        with pytest.raises(ValueError, match=expected):
            validate_artifacts(artifacts)
        return
    elif mutation in {"team_count", "duplicate_id", "foreign_tenant", "missing_label"}:
        teams = [json.loads(line) for line in artifacts["teams.jsonl"].splitlines()]
        truths = [json.loads(line) for line in artifacts["ground_truth.jsonl"].splitlines()]
        if mutation == "team_count":
            teams.pop()
        elif mutation == "duplicate_id":
            teams[0]["members"].append(dict(teams[0]["members"][0]))
        elif mutation == "foreign_tenant":
            teams[0]["repository"]["tenant_id"] = "foreign-tenant"
        else:
            anomaly_truth = next(row for row in truths if row["team_id"] == "team-009")
            for label in anomaly_truth["labels"]:
                if label["rule_id"] == "stale_pr":
                    label["label"] = "negative"
        artifacts["teams.jsonl"] = b"".join(
            (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode()
            for row in teams
        )
        artifacts["ground_truth.jsonl"] = b"".join(
            (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode()
            for row in truths
        )
        # Refresh hashes only for structural negative controls so validation reaches schema checks.
        manifest = json.loads(artifacts["manifest.json"])
        for name in ("teams.jsonl", "ground_truth.jsonl"):
            manifest["files"][name] = {
                "sha256": hashlib.sha256(artifacts[name]).hexdigest(),
                "bytes": len(artifacts[name]),
            }
        material = "".join(
            f"{name}\0{manifest['files'][name]['sha256']}\n" for name in sorted(manifest["files"])
        )
        manifest["dataset_sha256"] = hashlib.sha256(material.encode()).hexdigest()
        artifacts["manifest.json"] = (
            json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
    with pytest.raises(ValueError, match=expected):
        validate_artifacts(artifacts)


def test_generator_source_has_no_network_client_imports() -> None:
    path = Path(__file__).parents[2] / "app" / "benchmark" / "generator.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported.update(
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    )
    assert not imported.intersection({"httpx", "requests", "urllib", "socket", "github"})


def test_generation_succeeds_with_socket_access_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: object, **kwargs: object) -> None:
        raise AssertionError("offline generation attempted a network socket")

    monkeypatch.setattr(socket, "socket", blocked)
    artifacts = build_artifacts(MASTER_SEED + 2)
    validate_artifacts(artifacts)


def test_supplementary_sparse_team_marks_review_rules_unobservable() -> None:
    """A zero-human-review stress fixture complements the fixed 65-team corpus."""
    team_id = "team-066"
    scenario = {
        "team_id": team_id,
        "anomalies": [],
        "observation_overrides": [
            {
                "rule_id": rule_id,
                "evaluation_unit": "team",
                "intended_label": "unobservable",
                "reason": "no_human_reviews_in_observation_window",
            }
            for rule_id in ("review_latency", "review_concentration")
        ],
    }
    data, truth = _generate_team(
        MASTER_SEED + 66,
        team_id,
        "healthy_collaboration",
        index=0,
        edge=None,
        scenario=scenario,
    )
    data["reviews"] = []
    labels = {label["rule_id"]: label for label in truth["labels"]}

    assert team_id == data["team_id"]
    assert data["reviews"] == []
    for rule_id in ("review_latency", "review_concentration"):
        assert labels[rule_id]["label"] == "unobservable"
        assert labels[rule_id]["observability"] == "limited"


def test_supplementary_bot_only_reviews_do_not_create_human_observability() -> None:
    """A bot-only review history is distinct from an empty review history."""
    team_id = "team-067"
    scenario = {
        "team_id": team_id,
        "anomalies": [],
        "observation_overrides": [
            {
                "rule_id": rule_id,
                "evaluation_unit": "team",
                "intended_label": "unobservable",
                "reason": "no_human_reviews_in_observation_window",
            }
            for rule_id in ("review_latency", "review_concentration")
        ],
    }
    data, truth = _generate_team(
        MASTER_SEED + 67,
        team_id,
        "healthy_collaboration",
        index=0,
        edge="bot_heavy",
        scenario=scenario,
    )
    bot_logins = {
        member["login"] for member in data["members"] if member["login"].endswith("[bot]")
    }
    data["reviews"] = [
        review for review in data["reviews"] if review["reviewer_login"] in bot_logins
    ]
    labels = {label["rule_id"]: label for label in truth["labels"]}

    assert data["reviews"]
    assert all(review["reviewer_login"] in bot_logins for review in data["reviews"])
    for rule_id in ("review_latency", "review_concentration"):
        assert labels[rule_id]["label"] == "unobservable"
        assert labels[rule_id]["observability"] == "limited"
