from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.benchmark.generator import EXPECTED_TEAM_COUNT, write_dataset
from app.benchmark.runner import _score_rule, evaluate_benchmark, render_report


def test_runner_scores_all_rules_and_renders_reproducible_report(
    tmp_path: Path,
) -> None:
    dataset_dir = tmp_path / "benchmark"
    write_dataset(dataset_dir)

    first = evaluate_benchmark(dataset_dir)
    second = evaluate_benchmark(dataset_dir)

    assert first == second
    assert len(first["dataset_sha256"]) == 64
    assert first["team_count"] == EXPECTED_TEAM_COUNT
    assert first["ground_truth_approval_status"] == "proposed_pending_human_review"
    assert first["observation_window"] == {
        "start": "2025-01-01T00:00:00Z",
        "end": "2025-03-26T00:00:00Z",
    }
    assert {score["rule_id"] for score in first["rules"]} == {
        "module_coverage_risk",
        "review_concentration",
        "review_latency",
        "review_too_fast",
        "stale_issue",
        "stale_pr",
        "wip_limit",
    }
    assert all(score["n"] > 0 for score in first["rules"])
    latency = next(score for score in first["rules"] if score["rule_id"] == "review_latency")
    assert "edge-057" in latency["false_positives"]

    report = render_report(first)
    assert first["dataset_sha256"] in report
    assert "2025-01-01T00:00:00Z` to `2025-03-26T00:00:00Z" in report
    assert "Dataset SHA-256 (from manifest)" in report
    assert "ADR-010 — Level-5 evidence" in report
    assert "False positives" in report
    assert "False negatives" in report
    assert "Synthetic Regression & Boundary Suite" in report
    assert "human-eval-results.md" in report
    assert "pending human approval" in report
    assert "synthetic-" not in report
    assert report == render_report(second)


def test_report_lists_versioned_false_positive_and_false_negative_units() -> None:
    labels = [
        {
            "rule_id": "stale_pr",
            "evaluation_unit": "team",
            "unit_id": "team-positive",
            "label": "positive",
        },
        {
            "rule_id": "stale_pr",
            "evaluation_unit": "team",
            "unit_id": "team-negative",
            "label": "negative",
        },
        {
            "rule_id": "stale_pr",
            "evaluation_unit": "team",
            "unit_id": "team-unobservable",
            "label": "unobservable",
        },
    ]
    score = _score_rule(
        "stale_pr",
        1,
        labels,
        {
            ("stale_pr", "team", "team-negative"): 1,
            ("stale_pr", "team", "team-unobservable"): 1,
        },
    )
    report = render_report(
        {
            "team_count": 60,
            "observation_window": {
                "start": "2025-01-01T00:00:00Z",
                "end": "2025-03-26T00:00:00Z",
            },
            "generator_version": "test",
            "master_seed": 1,
            "dataset_sha256": "a" * 64,
            "ground_truth_approval_status": "proposed_pending_human_review",
            "rules": [score],
        }
    )

    assert score["false_positives"] == ["team-negative"]
    assert score["false_negatives"] == ["team-positive"]
    assert score["unobservable_predictions_n"] == 1
    assert "`stale_pr@v1` — `team-negative`" in report
    assert "`stale_pr@v1` — `team-positive`" in report


def test_runner_rejects_seed_or_rule_version_mismatch(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "benchmark"
    write_dataset(dataset_dir)

    with pytest.raises(ValueError, match="dataset seed mismatch"):
        evaluate_benchmark(dataset_dir, expected_seed=1)

    path = dataset_dir / "manifest.json"
    manifest_data = json.loads(path.read_text(encoding="utf-8"))
    manifest_data["rule_compatibility"]["review_latency"] = 1
    path.write_text(json.dumps(manifest_data), encoding="utf-8")
    with pytest.raises(ValueError, match="rule versions do not match"):
        evaluate_benchmark(dataset_dir)
