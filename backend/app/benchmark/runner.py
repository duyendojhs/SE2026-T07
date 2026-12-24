"""Offline evaluation of the shipped rules against synthetic ground truth."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from app.benchmark.generator import MASTER_SEED, validate_artifacts, write_dataset
from app.metrics.service import (
    IssueFact,
    PrFact,
    ReviewFact,
    review_concentration_hhi,
    review_latency_hours,
    stale_issue_count,
    stale_pr_count,
    wip_count,
)
from app.readiness.service import (
    PrFileFact,
    PrReviewFact,
    build_readiness_matrix,
    evaluate_coverage_risks,
)
from app.rules.engine import build_facts, evaluate_rules
from app.rules.registry import RuleRegistry
from app.rules.review_depth import PrReviewDepthFact, evaluate_review_depths

_REPO_ROOT = Path(__file__).resolve().parents[3]
_RULES_DIR = Path(__file__).resolve().parents[1] / "rules" / "definitions"
_ARTIFACT_NAMES = ("teams.jsonl", "ground_truth.jsonl", "manifest.json")
_SPECIAL_RULES = {"module_coverage_risk", "review_too_fast"}


def _datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value)


def _required_datetime(value: str | None, field: str) -> datetime:
    parsed = _datetime(value)
    if parsed is None:
        raise ValueError(f"benchmark record is missing {field}")
    return parsed


def _jsonl(content: bytes) -> list[dict[str, Any]]:
    return [json.loads(line) for line in content.splitlines()]


def validate_rule_compatibility(manifest: dict[str, Any], registry: RuleRegistry) -> None:
    expected = manifest.get("rule_compatibility")
    current = {rule.id: rule.version for rule in registry.list()}
    if expected != current:
        raise ValueError(
            "benchmark rule versions do not match the shipped registry: "
            f"manifest={expected}, registry={current}"
        )


def _record_prediction(
    predictions: dict[tuple[str, str, str], int],
    rule_id: str,
    evaluation_unit: str,
    unit_id: str,
    version: int,
) -> None:
    key = (rule_id, evaluation_unit, unit_id)
    if key in predictions:
        raise ValueError(f"duplicate rule prediction: {key}")
    predictions[key] = version


def _team_predictions(
    team: dict[str, Any], registry: RuleRegistry
) -> dict[tuple[str, str, str], int]:
    repo_id = team["repository"]["id"]
    team_id = team["team_id"]
    as_of = _required_datetime(team["observation_window"]["end"], "observation end")
    prs = [
        PrFact(
            number=pr["number"],
            state=pr["state"],
            is_draft=pr["is_draft"],
            created_at=_required_datetime(pr["created_at"], "PR created_at"),
            merged_at=_datetime(pr["merged_at"]),
            closed_at=_datetime(pr["closed_at"]),
            last_activity_at=_datetime(pr["last_activity_at"]),
            repo_id=repo_id,
        )
        for pr in team["pull_requests"]
    ]
    issues = [
        IssueFact(
            number=issue["number"],
            state=issue["state"],
            created_at=_required_datetime(issue["created_at"], "issue created_at"),
            closed_at=_datetime(issue["closed_at"]),
            last_activity_at=_datetime(issue["last_activity_at"]),
            milestone_title=issue["milestone_title"],
        )
        for issue in team["issues"]
    ]
    pr_by_id = {pr["id"]: pr for pr in team["pull_requests"]}
    reviews = [
        ReviewFact(
            pr_number=pr_by_id[review["pr_id"]]["number"],
            reviewer_login=review["reviewer_login"],
            submitted_at=submitted_at,
            state=review["state"],
            repo_id=repo_id,
        )
        for review in team["reviews"]
        if (submitted_at := _datetime(review["submitted_at"])) is not None
    ]
    metrics = [
        stale_pr_count(prs, as_of),
        stale_issue_count(issues, as_of),
        wip_count(prs, as_of),
        review_latency_hours(prs, reviews, as_of),
        review_concentration_hhi(reviews, as_of),
    ]
    team_rules = [
        rule for rule in registry.list() if rule.scope == "team" and rule.id not in _SPECIAL_RULES
    ]
    predictions: dict[tuple[str, str, str], int] = {}
    for team_finding in evaluate_rules(team_rules, build_facts(metrics)):
        _record_prediction(
            predictions,
            team_finding.rule_id,
            "team",
            team_id,
            team_finding.rule_version,
        )

    pr_by_number = {pr["number"]: pr for pr in team["pull_requests"]}
    member_logins = [member["login"] for member in team["members"]]
    readiness_files = [
        PrFileFact(
            pr_number=pr_by_id[file["pr_id"]]["number"],
            path=file["path"],
            author_login=pr_by_id[file["pr_id"]]["author_login"],
        )
        for file in team["pr_files"]
    ]
    readiness_reviews = [
        PrReviewFact(
            pr_number=pr_by_id[review["pr_id"]]["number"],
            reviewer_login=review["reviewer_login"],
        )
        for review in team["reviews"]
    ]
    matrix = build_readiness_matrix(readiness_files, readiness_reviews, member_logins)
    for module_payload in evaluate_coverage_risks(
        registry.get("module_coverage_risk"), matrix, ai_flag_enabled=False
    ):
        _record_prediction(
            predictions,
            module_payload["rule_id"],
            "module",
            f"{team_id}:{module_payload['module']}",
            module_payload["rule_version"],
        )

    first_approvals: dict[str, datetime] = {}
    for review in team["reviews"]:
        submitted_at = _datetime(review["submitted_at"])
        if (
            submitted_at is None
            or review["state"].upper() != "APPROVED"
            or review["reviewer_login"].endswith("[bot]")
        ):
            continue
        current = first_approvals.get(review["pr_id"])
        if current is None or submitted_at < current:
            first_approvals[review["pr_id"]] = submitted_at
    comment_counts: Counter[int] = Counter(
        comment["parent_id"]
        for comment in team["comments"]
        if comment["parent_type"] == "pull_request"
    )
    review_depth_facts = [
        PrReviewDepthFact(
            number=pr["number"],
            additions=pr["additions"],
            deletions=pr["deletions"],
            created_at=_required_datetime(pr["created_at"], "PR created_at"),
            first_approval_at=first_approvals.get(pr["id"]),
            review_comment_count=comment_counts[pr["number"]],
            ai_signal=pr["ai_signal"],
        )
        for pr in team["pull_requests"]
    ]
    for review_payload in evaluate_review_depths(
        registry.get("review_too_fast"), review_depth_facts, ai_flag_enabled=False
    ):
        scope = str(review_payload["dedupe_key"]).rsplit(":pr-", 1)
        if len(scope) != 2 or not scope[1].isdigit():
            raise ValueError(f"review-depth finding has invalid PR scope: {review_payload}")
        pr = pr_by_number[int(scope[1])]
        _record_prediction(
            predictions,
            review_payload["rule_id"],
            "pull_request",
            pr["id"],
            review_payload["rule_version"],
        )
    return predictions


def _score_rule(
    rule_id: str,
    version: int,
    labels: list[dict[str, Any]],
    predictions: dict[tuple[str, str, str], int],
) -> dict[str, Any]:
    tp = fp = fn = tn = unobservable = unobservable_predictions = 0
    false_positives: list[str] = []
    false_negatives: list[str] = []
    for label in labels:
        key = (rule_id, label["evaluation_unit"], label["unit_id"])
        predicted_version = predictions.get(key)
        if predicted_version is not None and predicted_version != version:
            raise ValueError(
                f"prediction version mismatch for {key}: "
                f"prediction={predicted_version}, ground_truth={version}"
            )
        predicted = predicted_version is not None
        if label["label"] == "unobservable":
            unobservable += 1
            if predicted:
                unobservable_predictions += 1
            continue
        if label["label"] == "positive":
            if predicted:
                tp += 1
            else:
                fn += 1
                false_negatives.append(label["unit_id"])
        elif predicted:
            fp += 1
            false_positives.append(label["unit_id"])
        else:
            tn += 1

    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall
        else 0.0
        if precision is not None and recall is not None
        else None
    )
    false_positive_rate = fp / (fp + tn) if fp + tn else None
    return {
        "rule_id": rule_id,
        "rule_version": version,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "n": tp + fp + fn + tn,
        "positive_n": tp + fn,
        "negative_n": fp + tn,
        "unobservable_n": unobservable,
        "unobservable_predictions_n": unobservable_predictions,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "false_positive_rate": false_positive_rate,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
    }


def evaluate_benchmark(
    dataset_dir: Path,
    registry: RuleRegistry | None = None,
    expected_seed: int | None = None,
) -> dict[str, Any]:
    artifacts = {name: (dataset_dir / name).read_bytes() for name in _ARTIFACT_NAMES}
    validate_artifacts(artifacts)
    manifest = json.loads(artifacts["manifest.json"])
    if expected_seed is not None and manifest["master_seed"] != expected_seed:
        raise ValueError(
            f"dataset seed mismatch: expected {expected_seed}, found {manifest['master_seed']}"
        )
    active_registry = registry or RuleRegistry.from_directory(_RULES_DIR)
    validate_rule_compatibility(manifest, active_registry)
    teams = _jsonl(artifacts["teams.jsonl"])
    ground_truth = _jsonl(artifacts["ground_truth.jsonl"])
    predictions: dict[tuple[str, str, str], int] = {}
    for team in teams:
        for key, version in _team_predictions(team, active_registry).items():
            if key in predictions:
                raise ValueError(f"duplicate prediction across teams: {key}")
            predictions[key] = version

    labels = [label for truth in ground_truth for label in truth["labels"]]
    label_keys = {
        (label["rule_id"], label["evaluation_unit"], label["unit_id"]) for label in labels
    }
    unknown_predictions = set(predictions) - label_keys
    if unknown_predictions:
        raise ValueError(
            f"rule predictions lack ground-truth labels: {sorted(unknown_predictions)}"
        )
    rule_scores = [
        _score_rule(
            rule_id,
            version,
            [label for label in labels if label["rule_id"] == rule_id],
            predictions,
        )
        for rule_id, version in sorted(manifest["rule_compatibility"].items())
    ]
    return {
        "dataset_sha256": manifest["dataset_sha256"],
        "observation_window": manifest["observation_window"],
        "master_seed": manifest["master_seed"],
        "generator_version": manifest["generator_version"],
        "ground_truth_approval_status": manifest["ground_truth_approval_status"],
        "team_count": manifest["team_count"],
        "rules": rule_scores,
    }


def _metric(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.3f}"


def render_report(result: dict[str, Any]) -> str:
    lines = [
        "# Synthetic Regression & Boundary Suite",
        "",
        (
            "> Deterministic rule regression suite only: verifies rule logic and boundary "
            "behavior on synthetic teams. It is NOT proof of real-world accuracy, which is "
            "evaluated separately via blind human labeling in "
            "[`human-eval-results.md`](human-eval-results.md). Ground-truth labels remain "
            "pending human approval; do not use this report to make effectiveness claims or "
            "grade students."
        ),
        "",
        f"- Teams: {result['team_count']}",
        f"- Observation window: `{result['observation_window']['start']}` to `{result['observation_window']['end']}`",
        f"- Generator version: `{result['generator_version']}`",
        f"- Master seed: `{result['master_seed']}`",
        f"- Dataset SHA-256 (from manifest): `{result['dataset_sha256']}`",
        f"- Ground-truth status: `{result['ground_truth_approval_status']}`",
        "- Evidence decision: [`ADR-010 — Level-5 evidence`](../adr/ADR-010-level5-evidence.md)",
        "",
        "## Per-rule results",
        "",
        "| Rule | Scored n | Positive n | Negative n | Unobservable n | Unobservable predictions n | TP | FP | FN | TN | Precision | Recall | F1 | FPR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for score in result["rules"]:
        lines.append(
            f"| `{score['rule_id']}@v{score['rule_version']}` | {score['n']} | "
            f"{score['positive_n']} | {score['negative_n']} | {score['unobservable_n']} | "
            f"{score['unobservable_predictions_n']} | {score['tp']} | {score['fp']} | "
            f"{score['fn']} | {score['tn']} | "
            f"{_metric(score['precision'])} | {_metric(score['recall'])} | "
            f"{_metric(score['f1'])} | {_metric(score['false_positive_rate'])} |"
        )
    lines.extend(
        [
            "",
            "Precision, recall, F1, and FPR use the scored sample shown as `n`; unobservable labels are excluded. `N/A` means the metric has no valid denominator.",
            "",
            "## False positives",
            "",
        ]
    )
    false_positives = [
        (score, unit_id) for score in result["rules"] for unit_id in score["false_positives"]
    ]
    if false_positives:
        lines.extend(
            f"- `{score['rule_id']}@v{score['rule_version']}` — `{unit_id}`"
            for score, unit_id in false_positives
        )
    else:
        lines.append("None.")
    lines.extend(["", "## False negatives", ""])
    false_negatives = [
        (score, unit_id) for score in result["rules"] for unit_id in score["false_negatives"]
    ]
    if false_negatives:
        lines.extend(
            f"- `{score['rule_id']}@v{score['rule_version']}` — `{unit_id}`"
            for score, unit_id in false_negatives
        )
    else:
        lines.append("None.")
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "- Rule confidence is categorical (`low`/`medium`/`high`), not a calibrated probability; calibration metrics are not reported.",
            "- Synthetic scenarios test deterministic rule regressions and boundary conditions; they do not represent real student activity or real-world accuracy (see `docs/04-quality/human-eval-results.md`). Ground-truth taxonomy and labels are pending human approval.",
            "- Results are reproducible from the master seed and the dataset manifest; they are not a field-study or effectiveness result.",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the shipped rules against the offline synthetic benchmark"
    )
    parser.add_argument("--seed", type=int, default=MASTER_SEED)
    parser.add_argument("--dataset-dir", type=Path, default=_REPO_ROOT / "benchmark")
    parser.add_argument(
        "--report",
        type=Path,
        default=_REPO_ROOT / "docs" / "04-quality" / "benchmark-results.md",
    )
    args = parser.parse_args(argv)
    try:
        if not args.dataset_dir.exists():
            write_dataset(args.dataset_dir, args.seed)
        result = evaluate_benchmark(args.dataset_dir, expected_seed=args.seed)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_report(result), encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"benchmark failed: {exc}", file=sys.stderr)
        return 2
    print(f"Dataset SHA-256 (from manifest): {result['dataset_sha256']}")
    print(f"Report written to {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
