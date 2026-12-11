"""Review-depth rule fixture tests (issue #50, FR-25)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import app.rules as rules_package
from app.rules import RuleRegistry, evaluate_review_depth
from app.rules.review_depth import PrReviewDepthFact

CREATED = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def rule():
    definitions = Path(rules_package.__file__).parent / "definitions"
    return RuleRegistry.from_directory(definitions).get("review_too_fast")


def fact(
    *,
    additions: int = 300,
    deletions: int = 200,
    approval_minutes: float | None = 3,
    comments: int = 0,
    ai_signal: bool = False,
    ai_signal_reason: str | None = None,
) -> PrReviewDepthFact:
    return PrReviewDepthFact(
        number=42,
        additions=additions,
        deletions=deletions,
        created_at=CREATED,
        first_approval_at=(
            CREATED + timedelta(minutes=approval_minutes)
            if approval_minutes is not None
            else None
        ),
        review_comment_count=comments,
        ai_signal=ai_signal,
        ai_signal_reason=ai_signal_reason,
    )


def test_500_line_pr_approved_in_3_minutes_without_ai_signal_fires() -> None:
    payload = evaluate_review_depth(rule(), fact(), ai_flag_enabled=False)
    assert payload is not None
    assert payload["rule_id"] == "review_too_fast"
    assert payload["evidence"]["pr_changed_lines"] == 500
    assert payload["evidence"]["first_approval_minutes"] == 3.0
    assert payload["evidence"]["review_comment_count"] == 0
    assert payload["ai_annotation"] is None
    assert "not fraud detection" in payload["inference_limit"]


def test_same_pr_with_4_comments_does_not_fire() -> None:
    assert evaluate_review_depth(rule(), fact(comments=4), ai_flag_enabled=False) is None


def test_ai_flag_disabled_still_fires_without_annotation() -> None:
    payload = evaluate_review_depth(
        rule(), fact(ai_signal=True, ai_signal_reason="branch_prefix"), ai_flag_enabled=False
    )
    assert payload is not None
    assert payload["ai_annotation"] is None


def test_ai_flag_enabled_attaches_annotation_only() -> None:
    payload = evaluate_review_depth(
        rule(), fact(ai_signal=True, ai_signal_reason="branch_prefix"), ai_flag_enabled=True
    )
    assert payload is not None
    assert payload["ai_annotation"] == "branch_prefix"


def test_edge_exactly_400_lines_and_5_minutes_does_not_fire() -> None:
    payload = evaluate_review_depth(
        rule(),
        fact(additions=200, deletions=200, approval_minutes=5),
        ai_flag_enabled=True,
    )
    assert payload is None


def test_edge_399_lines_fast_approval_does_not_fire() -> None:
    payload = evaluate_review_depth(
        rule(), fact(additions=399, deletions=0, approval_minutes=1), ai_flag_enabled=True
    )
    assert payload is None


def test_no_approval_does_not_fire() -> None:
    payload = evaluate_review_depth(
        rule(), fact(approval_minutes=None), ai_flag_enabled=False
    )
    assert payload is None


def test_payload_names_no_person() -> None:
    payload = evaluate_review_depth(rule(), fact(), ai_flag_enabled=False)
    assert payload is not None
    assert payload["scope"] == "team"
    assert payload["dedupe_key"] == "review_too_fast@v1:team:pr-42"
    text = repr(payload).lower()
    for forbidden in ("author_login", "reviewer", "assignee", "email"):
        assert forbidden not in text
