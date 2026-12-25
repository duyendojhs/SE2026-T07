"""Offline unit tests for the metrics module (issue #39)."""

from datetime import UTC, datetime, timedelta

from app.metrics import (
    WEAK_SIGNAL_MIN_N,
    IssueFact,
    MetricResult,
    PrFact,
    ReviewFact,
    all_milestones,
    cycle_time_hours,
    issues_closed_per_week,
    issues_opened_per_week,
    milestone_completion,
    prs_awaiting_review,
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


def test_weak_signal_boundary_is_n_less_than_six() -> None:
    assert WEAK_SIGNAL_MIN_N == 6
    five = MetricResult("x", 1.0, AS_OF, 5)
    six = MetricResult("x", 1.0, AS_OF, 6)
    assert five.weak_signal is True
    assert six.weak_signal is False


def test_prs_awaiting_review_counts_unreviewed_open_non_draft_prs() -> None:
    prs = [pr(1, 2), pr(2, 2), pr(3, 2, is_draft=True), pr(4, 2, state="closed")]
    reviews = [
        ReviewFact(1, "alice", AS_OF - timedelta(days=1)),
        ReviewFact(2, "dependabot[bot]", AS_OF - timedelta(days=1)),
    ]
    result = prs_awaiting_review(prs, reviews, AS_OF)
    assert result.value == 1.0  # PR 1 reviewed, PR 2 bot-only, PR 3 draft, PR 4 closed
    assert result.n == 4


def test_milestone_completion_empty_milestone_is_hidden() -> None:
    result = milestone_completion([], "Sprint 2", AS_OF)
    assert result.value is None
    assert result.n == 0
    assert result.weak_signal is True
    assert result.meta["done"] == 0
    assert result.meta["total"] == 0
    assert result.meta["label"] == "0/0 issues"
    assert result.meta["hidden"] is True
    assert all_milestones([], AS_OF) == []
    other = [IssueFact(1, "open", AS_OF, milestone_title="Other")]
    assert [r.meta["milestone"] for r in all_milestones(other, AS_OF)] == ["Other"]


def test_milestone_completion_reports_percent_and_x_over_y_label() -> None:
    issues = [
        IssueFact(1, "closed", AS_OF, milestone_title="Sprint 2"),
        IssueFact(2, "closed", AS_OF, milestone_title="Sprint 2"),
        IssueFact(3, "closed", AS_OF, milestone_title="Sprint 2"),
        IssueFact(4, "closed", AS_OF, milestone_title="Sprint 2"),
        IssueFact(5, "closed", AS_OF, milestone_title="Other"),
        IssueFact(6, "open", AS_OF, milestone_title="Sprint 2"),
        IssueFact(7, "open", AS_OF, milestone_title="Sprint 2"),
        IssueFact(8, "open", AS_OF, milestone_title="Sprint 2"),
        IssueFact(9, "open", AS_OF, milestone_title="Sprint 2"),
    ]
    result = milestone_completion(issues, "Sprint 2", AS_OF)
    assert result.value == 50.0
    assert result.meta["done"] == 4
    assert result.meta["total"] == 8
    assert result.meta["label"] == "4/8 issues"
    assert result.meta["percent"] == 50.0
    assert result.meta["hidden"] is False
    assert result.weak_signal is False
    assert result.to_dict()["unit"] == "percent"
    # 3 of 4 closed is 75.0 but still a weak signal (n < 6).
    small = [
        IssueFact(1, "closed", AS_OF, milestone_title="Tiny"),
        IssueFact(2, "closed", AS_OF, milestone_title="Tiny"),
        IssueFact(3, "closed", AS_OF, milestone_title="Tiny"),
        IssueFact(4, "open", AS_OF, milestone_title="Tiny"),
    ]
    tiny = milestone_completion(small, "Tiny", AS_OF)
    assert tiny.value == 75.0
    assert tiny.meta["label"] == "3/4 issues"
    assert tiny.weak_signal is True
    assert [r.meta["milestone"] for r in all_milestones(issues, AS_OF)] == [
        "Other",
        "Sprint 2",
    ]


def test_scope_change_counts_assignments_in_window() -> None:
    issues = [
        IssueFact(1, "open", AS_OF, milestone_assigned_at=AS_OF - timedelta(days=3)),
        IssueFact(2, "open", AS_OF, milestone_assigned_at=AS_OF - timedelta(days=30)),
        IssueFact(3, "open", AS_OF),
    ]
    result = scope_change(issues, AS_OF)
    assert result.value == 1.0
    assert result.n == 2
    assert result.meta["status"] == "known"


def test_scope_change_without_timestamps_is_unknown_not_zero() -> None:
    issues = [IssueFact(1, "open", AS_OF, milestone_title="Sprint 2")]
    result = scope_change(issues, AS_OF)
    assert result.value is None
    assert result.n == 0
    assert result.weak_signal is True
    assert result.meta == {"window_days": 7, "status": "unknown"}


def test_snapshot_is_deterministic() -> None:
    prs = [merged_pr(i, float(i * 10)) for i in range(1, 7)]
    issues = [IssueFact(1, "open", AS_OF - timedelta(days=1))]
    first = [r.to_dict() for r in team_snapshot(prs, issues, [], AS_OF)]
    second = [r.to_dict() for r in team_snapshot(prs, issues, [], AS_OF)]
    assert first == second
    assert all(not r["weak_signal"] for r in first if r["key"] == "cycle_time_hours")


def test_stale_counts_include_oldest_numbers_for_single_repo_only() -> None:
    single_repo_prs = [
        PrFact(
            number=10,
            state="open",
            is_draft=False,
            created_at=AS_OF - timedelta(days=40),
            last_activity_at=AS_OF - timedelta(days=20),
            repo_id="repo-a",
        ),
        PrFact(
            number=5,
            state="open",
            is_draft=False,
            created_at=AS_OF - timedelta(days=40),
            last_activity_at=AS_OF - timedelta(days=35),
            repo_id="repo-a",
        ),
    ]
    single_res = stale_pr_count(single_repo_prs, AS_OF)
    assert single_res.meta["pr_numbers"] == [5, 10]
    assert single_res.meta["repo_id"] == "repo-a"

    multi_repo_issues = [
        IssueFact(
            1,
            "open",
            AS_OF - timedelta(days=30),
            repo_id="repo-a",
            repo_full_name="org/frontend",
        ),
        IssueFact(
            2,
            "open",
            AS_OF - timedelta(days=30),
            repo_id="repo-b",
            repo_full_name="org/backend",
        ),
    ]
    multi_res = stale_issue_count(multi_repo_issues, AS_OF)
    assert multi_res.value == 2.0
    assert "issue_numbers" not in multi_res.meta


def test_all_milestones_disambiguates_duplicate_titles_across_repos() -> None:
    issues = [
        IssueFact(
            1,
            "closed",
            AS_OF - timedelta(days=5),
            milestone_title="Sprint 1",
            repo_id="repo-a",
            repo_full_name="org/backend",
        ),
        IssueFact(
            2,
            "closed",
            AS_OF - timedelta(days=4),
            milestone_title="Sprint 1",
            repo_id="repo-a",
            repo_full_name="org/backend",
        ),
        IssueFact(
            1,
            "open",
            AS_OF - timedelta(days=5),
            milestone_title="Sprint 1",
            repo_id="repo-b",
            repo_full_name="org/frontend",
        ),
        IssueFact(
            2,
            "open",
            AS_OF - timedelta(days=4),
            milestone_title="Sprint 1",
            repo_id="repo-b",
            repo_full_name="org/frontend",
        ),
        IssueFact(
            3,
            "open",
            AS_OF - timedelta(days=3),
            milestone_title="Unique Milestone",
            repo_id="repo-b",
            repo_full_name="org/frontend",
        ),
    ]
    results = {r.meta["milestone"]: r for r in all_milestones(issues, AS_OF)}
    assert set(results) == {
        "Unique Milestone",
        "org/backend: Sprint 1",
        "org/frontend: Sprint 1",
    }
    assert results["org/backend: Sprint 1"].value == 100.0
    assert results["org/backend: Sprint 1"].meta["raw_milestone"] == "Sprint 1"
    assert results["org/backend: Sprint 1"].meta["repo_id"] == "repo-a"
    assert results["org/frontend: Sprint 1"].value == 0.0
    assert results["org/frontend: Sprint 1"].meta["repo_id"] == "repo-b"


def test_self_reply_excluded_from_awaiting_review_latency_and_hhi() -> None:
    created = AS_OF - timedelta(hours=10)
    open_pr = PrFact(1, "open", False, created, repo_id="repo-a")
    pr_with_unknown_author = PrFact(2, "open", False, created, repo_id="repo-a")

    # Case 1: Only the author's own reply + a bot review -> still awaiting, no latency, no HHI.
    only_self = [
        ReviewFact(
            1,
            "Alice",
            created + timedelta(hours=2),
            state="COMMENTED",
            repo_id="repo-a",
            author_login="alice",
        ),
        ReviewFact(
            1,
            "dependabot[bot]",
            created + timedelta(hours=1),
            state="COMMENTED",
            repo_id="repo-a",
            author_login="alice",
        ),
    ]
    assert prs_awaiting_review([open_pr], only_self, AS_OF).value == 1.0
    assert review_latency_hours([open_pr], only_self, AS_OF).value is None
    hhi_self = review_concentration_hhi(only_self, AS_OF)
    assert hhi_self.value is None
    assert hhi_self.n == 0
    assert hhi_self.meta["bot_reviews_excluded"] == 1

    # Case 2: Author self-reply at +2h before bob's real review at +6h -> latency is 6h, HHI counts bob only.
    with_peer = [
        *only_self,
        ReviewFact(
            1,
            "bob",
            created + timedelta(hours=6),
            state="APPROVED",
            repo_id="repo-a",
            author_login="alice",
        ),
    ]
    assert prs_awaiting_review([open_pr], with_peer, AS_OF).value == 0.0
    assert review_latency_hours([open_pr], with_peer, AS_OF).value == 6.0
    hhi_peer = review_concentration_hhi(with_peer, AS_OF)
    assert hhi_peer.value == 1.0
    assert hhi_peer.n == 1

    # Case 3: Unknown/withdrawn PR author (author_login=None) keeps valid human peer review.
    unknown_author_review = [
        ReviewFact(
            2,
            "carol",
            created + timedelta(hours=3),
            state="COMMENTED",
            repo_id="repo-a",
            author_login=None,
        )
    ]
    assert prs_awaiting_review([pr_with_unknown_author], unknown_author_review, AS_OF).value == 0.0
    assert review_latency_hours([pr_with_unknown_author], unknown_author_review, AS_OF).value == 3.0
    assert review_concentration_hhi(unknown_author_review, AS_OF).n == 1
