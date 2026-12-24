from pathlib import Path

import app.rules as rules_package
from app.readiness.service import (
    PrFileFact,
    PrReviewFact,
    build_readiness_matrix,
    evaluate_coverage_risks,
)
from app.rules import RuleRegistry


def rule():
    definitions = Path(rules_package.__file__).parent / "definitions"
    return RuleRegistry.from_directory(definitions).get("module_coverage_risk")


def matrix(files: list[PrFileFact], reviews: list[PrReviewFact] | None = None):
    return build_readiness_matrix(files, reviews or [], ["synthetic-author", "synthetic-reviewer"])


def test_single_author_unreviewed_module_matches_with_module_only_evidence() -> None:
    readiness = matrix([PrFileFact(1, "backend/app/main.py", "synthetic-author")])
    payloads = evaluate_coverage_risks(rule(), readiness)
    assert len(payloads) == 1
    finding = payloads[0]
    assert finding["rule_id"] == "module_coverage_risk"
    assert finding["rule_version"] == 1
    assert finding["scope"] == "module"
    assert finding["module"] == "backend"
    assert finding["severity"] == "warning"
    assert finding["confidence"] == "medium"
    assert finding["priority_score"] == 65.0
    assert finding["dedupe_key"] == "module_coverage_risk@v1:module:backend"
    assert finding["evidence"] == {
        "module_author_count": 1,
        "module_review_count": 0,
        "module_pr_count": 1,
    }
    assert finding["falsification"] == rule().falsification
    assert "synthetic-author" not in repr(finding)


def test_more_than_one_author_or_any_review_prevents_finding() -> None:
    shared_module = [
        PrFileFact(1, "backend/app/main.py", "synthetic-author"),
        PrFileFact(2, "backend/app/api.py", "synthetic-author-2"),
    ]
    assert evaluate_coverage_risks(rule(), matrix(shared_module)) == []
    assert (
        evaluate_coverage_risks(
            rule(),
            matrix(
                [PrFileFact(1, "backend/app/main.py", "synthetic-author")],
                [PrReviewFact(1, "synthetic-reviewer")],
            ),
        )
        == []
    )


def test_missing_file_paths_disable_module_findings_and_ai_is_annotation_only() -> None:
    assert evaluate_coverage_risks(rule(), matrix([])) == []
    readiness = matrix([PrFileFact(1, "backend/app/main.py", "synthetic-author")])
    payload = evaluate_coverage_risks(
        rule(), readiness, {"backend": "branch_prefix"}, ai_flag_enabled=True
    )[0]
    assert payload["ai_annotation"] == "branch_prefix"
    without_annotation = evaluate_coverage_risks(
        rule(), readiness, {"backend": "branch_prefix"}, ai_flag_enabled=False
    )[0]
    assert without_annotation["ai_annotation"] is None
    assert payload["evidence"] == without_annotation["evidence"]
