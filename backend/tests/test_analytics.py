"""Weekly dashboard analytics (#318). Expected values are worked out by hand."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from app.metrics.analytics import weekly_analytics
from app.metrics.service import IssueFact, PrFact, ReviewFact

# Four weeks ending here; each week includes its end and excludes its start:
#   1: (11-12 12:00, 11-19 12:00]   2: (11-19 12:00, 11-26 12:00]
#   3: (11-26 12:00, 12-03 12:00]   4: (12-03 12:00, 12-10 12:00]
AS_OF = datetime(2026, 12, 10, 12, tzinfo=UTC)


def _at(month: int, day: int, hour: int = 0) -> datetime:
    return datetime(2026, month, day, hour, tzinfo=UTC)


def _pr(number: int, created: datetime, merged: datetime | None = None, repo: str = "a") -> PrFact:
    state = "closed" if merged else "open"
    return PrFact(
        number=number,
        state=state,
        is_draft=False,
        created_at=created,
        merged_at=merged,
        repo_id=repo,
    )


def _review(number: int, at: datetime, login: str = "ann", repo: str = "a") -> ReviewFact:
    return ReviewFact(pr_number=number, reviewer_login=login, submitted_at=at, repo_id=repo)


def test_first_review_counts_in_the_week_it_happened() -> None:
    prs = [
        _pr(1, _at(11, 18, 12)),  # created in week 1, reviewed in week 2 after 48 h
        _pr(1, _at(11, 20), repo="b"),  # same number, other repository: 30 h
        _pr(2, _at(12, 1)),  # bot review only
        _pr(3, _at(12, 1)),  # no review
        # Times without a zone are UTC: 10 h, blank reviewer still counts as human.
        _pr(4, datetime(2026, 12, 4, 0)),
        _pr(5, _at(11, 25, 12)),  # reviewed exactly at the end of week 2: 24 h
    ]
    reviews = [
        _review(1, _at(11, 20, 12)),
        _review(1, _at(11, 27, 12)),  # second review is not the first
        _review(1, _at(11, 21, 6), repo="b"),
        _review(2, _at(12, 1, 1), login="ci[bot]"),
        _review(4, datetime(2026, 12, 4, 10), login=""),
        _review(5, _at(11, 26, 12)),
    ]

    weekly = weekly_analytics(prs, [], reviews, AS_OF, 4)["weekly"]

    assert [week["first_review_n"] for week in weekly] == [0, 3, 0, 1]
    # Week 2 holds 24, 30 and 48 hours.
    assert [week["first_review_median_hours"] for week in weekly] == [None, 30.0, None, 10.0]


def test_counts_per_week_and_totals() -> None:
    prs = [
        _pr(1, _at(11, 1), merged=_at(11, 12, 12)),  # on the window start: outside
        _pr(2, _at(11, 1), merged=_at(11, 20)),  # week 2
        _pr(3, _at(11, 1), merged=_at(12, 3, 12)),  # end of week 3
        _pr(4, _at(11, 1), merged=AS_OF),  # week 4
        _pr(5, _at(11, 1), merged=_at(12, 11)),  # after the window
        _pr(6, _at(12, 1)),  # open: never merged, never counted
    ]
    issues = [
        IssueFact(number=1, state="open", created_at=_at(11, 19, 12)),  # end of week 1
        IssueFact(number=2, state="closed", created_at=_at(10, 1), closed_at=AS_OF),
        IssueFact(number=3, state="closed", created_at=_at(12, 5), closed_at=_at(12, 6)),
    ]

    result = weekly_analytics(prs, issues, [], AS_OF, 4)

    weekly = result["weekly"]
    assert [week["prs_merged"] for week in weekly] == [0, 1, 1, 1]
    assert [week["issues_opened"] for week in weekly] == [1, 0, 0, 1]
    assert [week["issues_closed"] for week in weekly] == [0, 0, 0, 2]
    assert result["totals"] == {"prs_merged": 3, "issues_opened": 2, "issues_closed": 2}
    assert result["weeks"] == 4
    assert result["window_start"] == "2026-11-12T12:00:00+00:00"
    assert result["window_end"] == "2026-12-10T12:00:00+00:00"
    assert weekly[0]["week_start"] == "2026-11-12T12:00:00+00:00"
    assert weekly[0]["week_end"] == "2026-11-19T12:00:00+00:00"


def test_window_times_are_utc_and_empty_data_has_no_median() -> None:
    local = AS_OF.astimezone(timezone(timedelta(hours=7)))

    result = weekly_analytics([], [], [], local, 8)

    assert result["window_end"] == "2026-12-10T12:00:00+00:00"
    assert result["window_start"] == "2026-10-15T12:00:00+00:00"
    assert len(result["weekly"]) == 8
    assert result["totals"] == {"prs_merged": 0, "issues_opened": 0, "issues_closed": 0}
    assert {week["first_review_median_hours"] for week in result["weekly"]} == {None}
    assert {week["first_review_n"] for week in result["weekly"]} == {0}
