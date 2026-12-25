"""Weekly dashboard analytics (#318). Expected values are worked out by hand."""

from __future__ import annotations

import random
import statistics
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from app.metrics.analytics import (
    flow_analytics,
    milestone_burnup,
    time_elapsed_percent,
    weekly_analytics,
)
from app.metrics.service import (
    IssueFact,
    PrFact,
    ReviewFact,
    all_milestones,
    cycle_time_hours,
    milestone_completion,
    stale_issue_count,
    stale_pr_count,
)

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


def _sized(number: int, created: datetime, merged: datetime, added: int, removed: int) -> PrFact:
    return PrFact(
        number=number,
        state="merged",
        is_draft=False,
        created_at=created,
        merged_at=merged,
        repo_id="a",
        additions=added,
        deletions=removed,
    )


def test_cycle_time_percentiles_and_review_phases() -> None:
    day = _at(12, 1)
    # Cycle times 10, 20, 30, 40 and 100 hours.
    prs = [
        _sized(number, day, day + timedelta(hours=hours), 1, 0)
        for number, hours in enumerate((10, 20, 30, 40, 100), start=1)
    ]
    prs.append(_sized(6, _at(10, 1), _at(11, 12, 12), 1, 0))  # merged on the window start
    prs.append(_pr(7, day))  # still open
    reviews = [
        _review(1, day + timedelta(hours=2)),  # waits 2 h, then 8 h to merge
        _review(2, day + timedelta(hours=20)),  # at the merge: waits 20 h, then 0 h
        _review(3, day + timedelta(hours=31)),  # after the merge: not a phase
        _review(4, day + timedelta(hours=1), login="ci[bot]"),
        _review(5, day + timedelta(hours=50)),  # waits 50 h, then 50 h
        _review(7, day + timedelta(hours=1)),  # open: not merged, not a phase
    ]

    cycle = flow_analytics(prs, [], reviews, AS_OF, 4)["cycle_time"]

    assert cycle == {
        "n": 5,
        "weak_signal": True,
        "p50_hours": 30.0,
        "p75_hours": 40.0,
        "p90_hours": pytest.approx(76.0),  # 40 + 0.6 * (100 - 40)
        "open_n": 1,
        "paired_n": 3,
        "first_review_wait_p50_hours": 20.0,  # of 2, 20, 50
        "review_to_merge_p50_hours": 8.0,  # of 8, 0, 50
    }


def test_p50_equals_the_present_cycle_time_median() -> None:
    prs = [
        _sized(n, _at(12, 1), _at(12, 1) + timedelta(hours=h), 1, 0)
        for n, h in enumerate((1, 3, 8, 9, 30, 31), start=1)
    ]

    cycle = flow_analytics(prs, [], [], AS_OF, 4)["cycle_time"]

    assert cycle["p50_hours"] == cycle_time_hours(prs, AS_OF).value == 8.5
    assert cycle["weak_signal"] is False


def test_pr_size_groups_keep_unknown_apart() -> None:
    lines = [(0, 0), (1, 0), (0, 99), (60, 40), (200, 199), (200, 200), (900, 0)]
    prs = [_sized(n, _at(12, 1), _at(12, 2), a, d) for n, (a, d) in enumerate(lines, start=1)]

    assert flow_analytics(prs, [], [], AS_OF, 4)["pr_sizes"] == {
        "n": 6,
        "unknown_n": 1,
        "threshold_lines": 400,
        "buckets": [
            {"key": "under_100", "count": 2},
            {"key": "from_100_to_399", "count": 2},
            {"key": "from_400", "count": 2},
        ],
    }


def test_open_items_by_days_since_last_activity() -> None:
    def idle(days: float) -> datetime:
        return AS_OF - timedelta(days=days)

    def open_pr(number: int, days: float, draft: bool = False) -> PrFact:
        return PrFact(
            number=number,
            state="open",
            is_draft=draft,
            created_at=_at(10, 1),
            last_activity_at=idle(days),
        )

    prs = [open_pr(1, 0), open_pr(2, 6.99), open_pr(3, 7, draft=True), open_pr(4, 13.99)]
    prs += [open_pr(5, 14), open_pr(6, 40)]
    prs.append(_pr(7, _at(10, 1), merged=_at(12, 1)))
    prs.append(_pr(8, _at(12, 11)))  # created after as_of
    issues = [
        IssueFact(number=1, state="open", created_at=idle(8)),  # no activity: creation date
        IssueFact(number=2, state="open", created_at=_at(10, 1), last_activity_at=idle(20)),
        IssueFact(number=3, state="closed", created_at=_at(10, 1)),
        IssueFact(number=4, state="open", created_at=_at(12, 11)),  # created after as_of
    ]

    result = flow_analytics(prs, issues, [], AS_OF, 4)

    assert result["open_age"] == {
        "stale_after_days": 14,
        "prs": {"under_7": 2, "from_7_to_14": 2, "over_14": 2},
        "issues": {"under_7": 0, "from_7_to_14": 1, "over_14": 1},
    }
    assert result["cycle_time"]["open_n"] == 6
    assert result["open_age"]["prs"]["over_14"] == stale_pr_count(prs, AS_OF).value
    assert result["open_age"]["issues"]["over_14"] == stale_issue_count(issues, AS_OF).value


def test_no_data_gives_zero_counts_and_no_percentiles() -> None:
    result = flow_analytics([], [], [], AS_OF, 8)

    cycle = result["cycle_time"]
    assert (cycle["n"], cycle["open_n"], cycle["paired_n"]) == (0, 0, 0)
    assert {cycle[key] for key in cycle if key.endswith("_hours")} == {None}
    assert result["pr_sizes"]["n"] == result["pr_sizes"]["unknown_n"] == 0


def _expected_flow(
    prs: list[PrFact], issues: list[IssueFact], reviews: list[ReviewFact], weeks: int
) -> dict[str, object]:
    """A second, deliberately plain calculation of the same block."""
    start = AS_OF - timedelta(weeks=weeks)
    merged = [p for p in prs if p.merged_at and start < p.merged_at <= AS_OF]
    hours = [(p.merged_at - p.created_at).total_seconds() / 3600 for p in merged if p.merged_at]
    waits, rest = [], []
    for p in merged:
        times = sorted(
            r.submitted_at
            for r in reviews
            if (r.repo_id, r.pr_number) == (p.repo_id, p.number)
            and not r.reviewer_login.endswith("[bot]")
            and r.submitted_at <= AS_OF
        )
        if times and p.merged_at and p.created_at <= times[0] <= p.merged_at:
            waits.append((times[0] - p.created_at).total_seconds() / 3600)
            rest.append((p.merged_at - times[0]).total_seconds() / 3600)

    def cut(values: list[float], percent: int) -> object:
        if len(values) < 2:
            return pytest.approx(values[0]) if values else None
        return pytest.approx(statistics.quantiles(values, n=100, method="inclusive")[percent - 1])

    sizes = [p.additions + p.deletions for p in merged]
    opened_prs = [p for p in prs if p.state == "open" and p.created_at <= AS_OF]
    opened_issues = [i for i in issues if i.state == "open" and i.created_at <= AS_OF]

    def ages(items: list[PrFact] | list[IssueFact]) -> dict[str, int]:
        days = [(AS_OF - (i.last_activity_at or i.created_at)) / timedelta(days=1) for i in items]
        return {
            "under_7": sum(d < 7 for d in days),
            "from_7_to_14": sum(7 <= d < 14 for d in days),
            "over_14": sum(d >= 14 for d in days),
        }

    return {
        "cycle_time": {
            "n": len(merged),
            "weak_signal": len(merged) < 6,
            "p50_hours": cut(hours, 50),
            "p75_hours": cut(hours, 75),
            "p90_hours": cut(hours, 90),
            "open_n": len(opened_prs),
            "paired_n": len(waits),
            "first_review_wait_p50_hours": cut(waits, 50),
            "review_to_merge_p50_hours": cut(rest, 50),
        },
        "pr_sizes": {
            "n": sum(s > 0 for s in sizes),
            "unknown_n": sum(s == 0 for s in sizes),
            "threshold_lines": 400,
            "buckets": [
                {"key": "under_100", "count": sum(0 < s < 100 for s in sizes)},
                {"key": "from_100_to_399", "count": sum(100 <= s < 400 for s in sizes)},
                {"key": "from_400", "count": sum(s >= 400 for s in sizes)},
            ],
        },
        "open_age": {
            "stale_after_days": 14,
            "prs": ages(opened_prs),
            "issues": ages(opened_issues),
        },
    }


@pytest.mark.parametrize("seed", range(60))
def test_flow_block_matches_a_second_calculation(seed: int) -> None:
    rng = random.Random(seed)

    def moment(after: datetime) -> datetime:
        # Whole days on purpose, so that 7, 14 and the window edges come up.
        return after + timedelta(days=rng.randint(0, 30), hours=rng.choice((0, 0, 1, 7)))

    prs: list[PrFact] = []
    reviews: list[ReviewFact] = []
    for number in range(rng.randint(0, 25)):
        created = moment(_at(10, 20))
        state = rng.choice(("open", "merged", "merged", "closed"))
        prs.append(
            PrFact(
                number=number,
                state=state,
                is_draft=rng.random() < 0.2,
                created_at=created,
                merged_at=moment(created) if state == "merged" else None,
                last_activity_at=moment(created) if rng.random() < 0.8 else None,
                repo_id=rng.choice("ab"),
                additions=rng.choice((0, 40, 99, 100, 399, 400, 2000)),
                deletions=rng.choice((0, 0, 1)),
            )
        )
        for _ in range(rng.randint(0, 3)):
            reviews.append(
                _review(
                    number, moment(created), rng.choice(("ann", "ci[bot]")), prs[-1].repo_id or ""
                )
            )
    issues = [
        IssueFact(
            number=number,
            state=rng.choice(("open", "closed")),
            created_at=moment(_at(10, 20)),
            last_activity_at=moment(_at(11, 1)) if rng.random() < 0.5 else None,
        )
        for number in range(rng.randint(0, 20))
    ]
    weeks = rng.choice((4, 8, 22))

    assert flow_analytics(prs, issues, reviews, AS_OF, weeks) == _expected_flow(
        prs, issues, reviews, weeks
    )


@pytest.mark.parametrize(
    ("as_of", "expected"),
    [
        (datetime(2026, 11, 30, 17, tzinfo=UTC), 0.0),  # before the first issue
        (_at(12, 1), 0.0),
        (datetime(2026, 12, 6, 8, 30, tzinfo=UTC), 50.0),
        (datetime(2026, 12, 11, 17, tzinfo=UTC), 100.0),  # the due date has ended
        (_at(12, 20), 100.0),
    ],
)
def test_time_elapsed_runs_to_the_end_of_the_due_date_in_the_team_zone(
    as_of: datetime, expected: float
) -> None:
    # First issue 1 Dec 00:00 UTC. The due date 11 Dec ends at 12 Dec 00:00 in
    # UTC+7, which is 11 Dec 17:00 UTC: 10 days and 17 hours = 257 hours.
    first = _at(12, 1)
    middle = first + timedelta(hours=128.5)
    moment = middle if expected == 50.0 else as_of

    result = time_elapsed_percent(first, date(2026, 12, 11), moment, "Asia/Ho_Chi_Minh")

    assert result == expected


def test_time_elapsed_is_null_without_a_due_date_and_full_when_it_passed_first() -> None:
    assert time_elapsed_percent(_at(12, 1), None, AS_OF, "UTC") is None
    assert time_elapsed_percent(_at(12, 9), date(2026, 12, 1), AS_OF, "UTC") == 100.0


def _issue(
    number: int,
    created: datetime,
    *,
    closed: datetime | None = None,
    state: str | None = None,
    joined: datetime | None = None,
    due: date | None = None,
    title: str = "v1",
) -> IssueFact:
    return IssueFact(
        number=number,
        state=state or ("closed" if closed else "open"),
        created_at=created,
        closed_at=closed,
        milestone_title=title,
        milestone_assigned_at=joined,
        milestone_due_on=due,
    )


def test_burnup_counts_what_a_known_time_shows_and_ends_on_the_present_numbers() -> None:
    # Eight weekly ends: 10-22, 10-29, 11-05, 11-12, 11-19, 11-26, 12-03, 12-10 (12:00).
    issues = [
        _issue(1, _at(11, 1), closed=_at(11, 18), due=date(2026, 12, 20)),
        _issue(2, _at(11, 1), state="closed"),  # closed, no close time
        _issue(3, _at(11, 1), closed=_at(11, 4), state="open"),  # not closed now
        # Closed before it was assigned: counts from when it joined.
        _issue(4, _at(11, 1), closed=_at(11, 4), joined=_at(11, 25), due=date(2026, 12, 31)),
        _issue(5, _at(12, 5), joined=_at(12, 6)),
        _issue(6, _at(11, 1), title="v2"),
    ]

    burnup = milestone_burnup(issues, ["v1"], AS_OF, 4, "UTC")

    assert len(burnup) == 1
    entry = burnup[0]
    assert entry["milestone"] == "v1"
    assert entry["due_on"] == "2026-12-31"  # the latest of the two
    assert entry["undated_closed_n"] == 1
    assert [(p["week_end"][5:10], p["scope"], p["completed"]) for p in entry["points"]] == [
        ("11-05", 3, 0),  # the two weeks before the first issue are left out
        ("11-12", 3, 0),
        ("11-19", 3, 1),
        ("11-26", 4, 2),
        ("12-03", 4, 2),
        ("12-10", 5, 3),  # the undated close appears only here
    ]
    assert entry["points"][-1]["week_end"] == "2026-12-10T12:00:00+00:00"


def test_burnup_has_eight_weeks_at_least_and_the_window_above_that() -> None:
    issues = [_issue(1, _at(1, 1))]

    for weeks, expected in ((4, 8), (8, 8), (22, 22)):
        entry = milestone_burnup(issues, ["v1"], AS_OF, weeks, "UTC")[0]
        assert len(entry["points"]) == expected
        assert entry["due_on"] is None and entry["time_elapsed_percent"] is None


def test_burnup_keeps_the_last_point_for_a_past_time_as_the_milestone_counts_it() -> None:
    # At 1 December both were not yet closed or assigned, but the milestone
    # metric reads the present state.
    issues = [
        _issue(1, _at(11, 1), closed=_at(12, 5)),
        _issue(2, _at(11, 1), joined=_at(12, 5)),
    ]

    entry = milestone_burnup(issues, ["v1"], _at(12, 1), 8, "UTC")[0]

    assert entry["points"][-1] == {
        "week_end": "2026-12-01T00:00:00+00:00",
        "scope": 2,
        "completed": 1,
    }
    assert entry["points"][-2]["scope"] == 1 and entry["points"][-2]["completed"] == 0
    assert entry["undated_closed_n"] == 1


@pytest.mark.parametrize("seed", range(80))
def test_burnup_matches_the_milestone_metric_and_a_second_calculation(seed: int) -> None:
    rng = random.Random(seed)

    def moment() -> datetime:
        return _at(9, 1) + timedelta(days=rng.randint(0, 110), hours=rng.choice((0, 12)))

    issues = []
    for number in range(rng.randint(1, 25)):
        created = moment()
        state = rng.choice(("open", "closed"))
        closed = moment() if state == "closed" and rng.random() < 0.8 else None
        issues.append(
            _issue(
                number,
                created,
                closed=closed,
                state=state,
                joined=moment() if rng.random() < 0.5 else None,
                title=rng.choice(("v1", "v2")),
            )
        )
    as_of = _at(12, 10, 12) - timedelta(days=rng.choice((0, 0, 30)))
    weeks = rng.choice((4, 8, 22))
    titles = [m.meta["milestone"] for m in all_milestones(issues, as_of)]

    burnup = milestone_burnup(issues, titles, as_of, weeks, "UTC")

    assert [entry["milestone"] for entry in burnup] == titles
    for entry in burnup:
        metric = milestone_completion(issues, entry["milestone"], as_of).meta
        mine = [
            i for i in issues if i.milestone_title == entry["milestone"] and i.created_at <= as_of
        ]
        expected = []
        for back in range(max(weeks, 8) - 1, 0, -1):
            end = as_of - timedelta(weeks=back)
            inside = [
                i for i in mine if max(i.created_at, i.milestone_assigned_at or i.created_at) <= end
            ]
            if inside:
                done = [i for i in inside if i.closed_at is not None and i.closed_at <= end]
                expected.append((end.isoformat(), len(inside), len(done)))
        expected.append((as_of.isoformat(), metric["total"], metric["done"]))
        points = [(p["week_end"], p["scope"], p["completed"]) for p in entry["points"]]
        assert points == expected
        assert all(completed <= scope for _, scope, completed in points)
