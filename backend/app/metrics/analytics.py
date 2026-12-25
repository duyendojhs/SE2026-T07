"""Team analytics over a window of weeks for the dashboard (#318, #319).

Pure computation: metadata facts in, JSON-ready values out. No database and
no clock. Weeks are the 7-day buckets of the weekly series, ending at
`as_of`.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.metrics.service import (
    DEFAULT_STALE_AFTER_DAYS,
    WEAK_SIGNAL_MIN_N,
    IssueFact,
    PrFact,
    ReviewFact,
    _is_stale,
    _median,
    _utc,
    _week_buckets,
    first_review_waits,
    issues_closed_per_week,
    issues_opened_per_week,
    prs_merged_per_week,
)

LARGE_PR_LINES = 400
AGE_MIDDLE_DAYS = 7


def _percentile(values: Sequence[float], share: float) -> float | None:
    """Linear interpolation between the closest ranks, so 0.5 is the median."""
    if not values:
        return None
    ordered = sorted(values)
    position = share * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (position - lower) * (ordered[upper] - ordered[lower])


def _cycle_time(
    merged: Sequence[PrFact], reviews: Sequence[ReviewFact], as_of: datetime, open_n: int
) -> dict[str, Any]:
    hours = [
        (_utc(pr.merged_at) - _utc(pr.created_at)).total_seconds() / 3600.0
        for pr in merged
        if pr.merged_at is not None
    ]
    waits: list[float] = []
    after_review: list[float] = []
    for pr, reviewed_at, wait in first_review_waits(merged, reviews, as_of):
        if pr.merged_at is not None and reviewed_at <= _utc(pr.merged_at):
            waits.append(wait)
            after_review.append((_utc(pr.merged_at) - reviewed_at).total_seconds() / 3600.0)
    return {
        "n": len(hours),
        "weak_signal": len(hours) < WEAK_SIGNAL_MIN_N,
        "p50_hours": _percentile(hours, 0.5),
        "p75_hours": _percentile(hours, 0.75),
        "p90_hours": _percentile(hours, 0.9),
        "open_n": open_n,
        "paired_n": len(waits),
        "first_review_wait_p50_hours": _median(waits),
        "review_to_merge_p50_hours": _median(after_review),
    }


def _pr_sizes(merged: Sequence[PrFact]) -> dict[str, Any]:
    lines = [pr.additions + pr.deletions for pr in merged]
    known = [count for count in lines if count > 0]
    small = sum(count < 100 for count in known)
    large = sum(count >= LARGE_PR_LINES for count in known)
    return {
        "n": len(known),
        "unknown_n": len(lines) - len(known),
        "threshold_lines": LARGE_PR_LINES,
        "buckets": [
            {"key": "under_100", "count": small},
            {"key": "from_100_to_399", "count": len(known) - small - large},
            {"key": "from_400", "count": large},
        ],
    }


def _age_groups(items: Sequence[PrFact] | Sequence[IssueFact], as_of: datetime) -> dict[str, int]:
    """Group open items by days since the last activity, as the stale counts do."""

    def idle_for(item: PrFact | IssueFact, days: int) -> bool:
        return _is_stale(item.state, item.last_activity_at, item.created_at, as_of, days)

    old = sum(idle_for(item, DEFAULT_STALE_AFTER_DAYS) for item in items)
    at_least_middle = sum(idle_for(item, AGE_MIDDLE_DAYS) for item in items)
    return {
        "under_7": len(items) - at_least_middle,
        "from_7_to_14": at_least_middle - old,
        "over_14": old,
    }


def flow_analytics(
    prs: Sequence[PrFact],
    issues: Sequence[IssueFact],
    reviews: Sequence[ReviewFact],
    as_of: datetime,
    weeks: int,
) -> dict[str, Any]:
    """Cycle time and size of the pull requests merged in the window, and open ages."""
    as_of = _utc(as_of)
    start = _week_buckets(as_of, weeks)[0][0]
    merged = [pr for pr in prs if pr.merged_at is not None and start < _utc(pr.merged_at) <= as_of]
    open_prs = [pr for pr in prs if pr.state.lower() == "open" and _utc(pr.created_at) <= as_of]
    open_issues = [
        issue
        for issue in issues
        if issue.state.lower() == "open" and _utc(issue.created_at) <= as_of
    ]
    return {
        "cycle_time": _cycle_time(merged, reviews, as_of, len(open_prs)),
        "pr_sizes": _pr_sizes(merged),
        "open_age": {
            "stale_after_days": DEFAULT_STALE_AFTER_DAYS,
            "prs": _age_groups(open_prs, as_of),
            "issues": _age_groups(open_issues, as_of),
        },
    }


def time_elapsed_percent(
    first: datetime, due_on: date | None, as_of: datetime, team_zone: str
) -> float | None:
    """Share of the time from `first` to the end of the due date that has passed.

    The due date ends at midnight in the team's time zone. 0 to 100; None
    without a due date.
    """
    if due_on is None:
        return None
    end = datetime.combine(due_on + timedelta(days=1), time.min, ZoneInfo(team_zone))
    first = _utc(first)
    if end <= first:
        return 100.0
    share = (_utc(as_of) - first) / (end - first)
    return round(min(max(share, 0.0), 1.0) * 100.0, 1)


def weekly_analytics(
    prs: Sequence[PrFact],
    issues: Sequence[IssueFact],
    reviews: Sequence[ReviewFact],
    as_of: datetime,
    weeks: int,
) -> dict[str, Any]:
    """Counts and first-review wait per week, with totals for the window.

    A pull request's wait belongs to the week of its first human review. A
    week without one has no median, never 0.
    """
    buckets = _week_buckets(as_of, weeks)
    merged = prs_merged_per_week(prs, as_of, weeks)
    opened = issues_opened_per_week(issues, as_of, weeks)
    closed = issues_closed_per_week(issues, as_of, weeks)
    waits = first_review_waits(prs, reviews, as_of)
    weekly: list[dict[str, Any]] = []
    for index, (start, end) in enumerate(buckets):
        hours = [wait for _, reviewed_at, wait in waits if start < reviewed_at <= end]
        weekly.append(
            {
                "week_start": start.isoformat(),
                "week_end": end.isoformat(),
                "prs_merged": merged[index].n,
                "issues_opened": opened[index].n,
                "issues_closed": closed[index].n,
                "first_review_median_hours": _median(hours),
                "first_review_n": len(hours),
            }
        )
    return {
        "weeks": weeks,
        "window_start": buckets[0][0].isoformat(),
        "window_end": buckets[-1][1].isoformat(),
        "weekly": weekly,
        "totals": {
            key: sum(week[key] for week in weekly)
            for key in ("prs_merged", "issues_opened", "issues_closed")
        },
    }
