"""Offline unit tests for the metrics module (issue #39)."""

from datetime import UTC, datetime, timedelta

from app.metrics import (
    IssueFact,
    PrFact,
    ReviewFact,
    cycle_time_hours,
    issues_closed_per_week,
    issues_opened_per_week,
    milestone_completion,
    prs_merged_per_week,
    review_concentration_hhi,
    review_latency_hours,
    scope_change,
    stale_issue_count,
    stale_pr_count,
    team_snapshot,
    throughput_per_week,
    wip_count,
)

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def pr(number: int, created_days_ago: int, **kwargs: object) -> PrFact:
    return PrFact(
        number=number,
        state=str(kwargs.pop("state", "open")),
        is_draft=bool(kwargs.pop("is_draft", False)),
        created_at=AS_OF - timedelta(days=created_days_ago),
        merged_at=kwargs.pop("merged_at", None),  # type: ignore[arg-type]
        closed_at=kwargs.pop("closed_at", None),  # type: ignore[arg-type]
        last_activity_at=kwargs.pop("last_activity_at", None),  # type: ignore[arg-type]
    )


def merged_pr(number: int, cycle_hours: float) -> PrFact:
    created = AS_OF - timedelta(days=30)
    return pr(number, 30, state="closed", merged_at=created + timedelta(hours=cycle_hours))


def test_cycle_time_median_excludes_censored_unmerged() -> None:
    prs = [merged_pr(1, 10), merged_pr(2, 20), merged_pr(3, 60), pr(4, 5)]
    result = cycle_time_hours(prs, AS_OF)
    assert result.value == 20.0
    assert result.n == 3
    assert result.meta["censored_n"] == 1
    assert result.weak_signal is True
    assert result.as_of == AS_OF


def test_cycle_time_empty_is_null_not_zero() -> None:
    result = cycle_time_hours([pr(1, 1)], AS_OF)
    assert result.value is None
    assert result.meta["censored_n"] == 1


def test_review_latency_uses_first_human_review() -> None:
    prs = [pr(1, 2), pr(2, 2)]
    reviews = [
        ReviewFact(1, "dependabot[bot]", AS_OF - timedelta(days=2) + timedelta(hours=1)),
        ReviewFact(1, "alice", AS_OF - timedelta(days=2) + timedelta(hours=4)),
        ReviewFact(2, "bob", AS_OF - timedelta(days=2) + timedelta(hours=8)),
    ]
    result = review_latency_hours(prs, reviews, AS_OF)
    assert result.value == 6.0
    assert result.n == 2


def test_wip_counts_open_non_draft_only() -> None:
    prs = [
        pr(1, 2),
        pr(2, 2, is_draft=True),
        pr(3, 2, state="closed"),
        pr(4, 2, merged_at=AS_OF - timedelta(days=1)),
    ]
    result = wip_count(prs, AS_OF)
    assert result.value == 1.0
    assert result.meta["draft_n"] == 1


def test_throughput_counts_merged_in_last_7_days() -> None:
    prs = [merged_pr(1, 10), pr(2, 1, merged_at=AS_OF - timedelta(days=2))]
    result = throughput_per_week(prs, AS_OF)
    assert result.value == 1.0
    assert result.n == 1


def test_stale_uses_last_activity_not_creation() -> None:
    recent_activity = pr(1, 40, last_activity_at=AS_OF - timedelta(days=1))
    idle = pr(2, 40, last_activity_at=AS_OF - timedelta(days=20))
    result = stale_pr_count([recent_activity, idle], AS_OF)
    assert result.value == 1.0


def test_stale_issue_count() -> None:
    issues = [
        IssueFact(1, "open", AS_OF - timedelta(days=30), last_activity_at=AS_OF),
        IssueFact(2, "open", AS_OF - timedelta(days=30)),
        IssueFact(3, "closed", AS_OF - timedelta(days=30)),
    ]
    assert stale_issue_count(issues, AS_OF).value == 1.0


def test_hhi_null_only_when_no_human_reviews() -> None:
    assert review_concentration_hhi([], AS_OF).value is None
    bot_only = [ReviewFact(1, "dependabot[bot]", AS_OF)]
    bot_result = review_concentration_hhi(bot_only, AS_OF)
    assert bot_result.value is None
    assert bot_result.meta["bot_reviews_excluded"] == 1


def test_hhi_single_reviewer_is_one() -> None:
    reviews = [ReviewFact(1, "alice", AS_OF), ReviewFact(2, "alice", AS_OF)]
    result = review_concentration_hhi(reviews, AS_OF)
    assert result.value == 1.0
    assert result.n == 2


def test_hhi_two_equal_reviewers_is_half() -> None:
    reviews = [ReviewFact(1, "alice", AS_OF), ReviewFact(1, "bob", AS_OF)]
    assert review_concentration_hhi(reviews, AS_OF).value == 0.5


def test_weekly_progress_buckets() -> None:
    issues = [
        IssueFact(1, "open", AS_OF - timedelta(days=1)),
        IssueFact(2, "closed", AS_OF - timedelta(days=10), closed_at=AS_OF - timedelta(days=1)),
    ]
    opened = issues_opened_per_week(issues, AS_OF, weeks=2)
    closed = issues_closed_per_week(issues, AS_OF, weeks=2)
    assert [r.value for r in opened] == [1.0, 1.0]
    assert [r.value for r in closed] == [0.0, 1.0]
    merged = prs_merged_per_week([pr(1, 1, merged_at=AS_OF)], AS_OF, weeks=1)
    assert merged[0].value == 1.0


def test_milestone_completion_empty_milestone() -> None:
    result = milestone_completion([], "Sprint 2", AS_OF)
    assert result.value is None
    assert result.n == 0
    assert result.meta == {"done": 0, "total": 0, "milestone": "Sprint 2"}


def test_milestone_completion_counts_closed_as_absolute_x_over_y() -> None:
    issues = [
        IssueFact(1, "closed", AS_OF, milestone_title="Sprint 2"),
        IssueFact(2, "open", AS_OF, milestone_title="Sprint 2"),
        IssueFact(3, "closed", AS_OF, milestone_title="Other"),
    ]
    result = milestone_completion(issues, "Sprint 2", AS_OF)
    assert result.value == 1.0
    assert result.meta["total"] == 2
    assert "percent" not in result.to_dict()


def test_scope_change_counts_assignments_in_window() -> None:
    issues = [
        IssueFact(1, "open", AS_OF, milestone_assigned_at=AS_OF - timedelta(days=3)),
        IssueFact(2, "open", AS_OF, milestone_assigned_at=AS_OF - timedelta(days=30)),
        IssueFact(3, "open", AS_OF),
    ]
    result = scope_change(issues, AS_OF)
    assert result.value == 1.0
    assert result.n == 2


def test_snapshot_is_deterministic() -> None:
    prs = [merged_pr(i, float(i * 10)) for i in range(1, 7)]
    issues = [IssueFact(1, "open", AS_OF - timedelta(days=1))]
    first = [r.to_dict() for r in team_snapshot(prs, issues, [], AS_OF)]
    second = [r.to_dict() for r in team_snapshot(prs, issues, [], AS_OF)]
    assert first == second
    assert all(not r["weak_signal"] for r in first if r["key"] == "cycle_time_hours")
