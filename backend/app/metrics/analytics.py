"""Team analytics over a window of weeks for the dashboard (#318, #319).

Pure computation: metadata facts in, JSON-ready values out. No database and
no clock. Weeks are the 7-day buckets of the weekly series, ending at
`as_of`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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
    milestone_completion,
    prs_merged_per_week,
)

LARGE_PR_LINES = 400
AGE_MIDDLE_DAYS = 7
BURNUP_MIN_WEEKS = 8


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


def _joined_at(issue: IssueFact) -> datetime:
    """When the issue is known to have been part of its milestone."""
    created = _utc(issue.created_at)
    if issue.milestone_assigned_at is None:
        return created
    return max(created, _utc(issue.milestone_assigned_at))


def milestone_burnup(
    issues: Sequence[IssueFact],
    titles: Sequence[str | Mapping[str, Any]],
    as_of: datetime,
    weeks: int,
    team_zone: str,
) -> list[dict[str, Any]]:
    """Scope and completed issues per week for each milestone.

    The last point is `milestone_completion` at `as_of`. Earlier points count
    only what a stored time shows, so history is approximate:

    - an issue is in scope from the later of its creation and its recorded
      assignment; assignments are only partly recorded;
    - a closed issue without a usable close time counts as completed only in
      the last point; `undated_closed_n` says how many there are;
    - a reopened issue has no close time and counts as open throughout;
    - for a past `as_of` the last point still reads the present state.

    Weeks before the milestone had an issue are left out.
    """
    as_of = _utc(as_of)
    buckets = _week_buckets(as_of, max(weeks, BURNUP_MIN_WEEKS))
    result: list[dict[str, Any]] = []
    for entry in titles:
        if isinstance(entry, str):
            display_title = entry
            raw_title = entry
            repo_id: str | None = None
        else:
            display_title = str(entry["milestone"])
            raw_title = str(entry.get("raw_milestone") or display_title)
            raw_repo = entry.get("repo_id")
            repo_id = str(raw_repo) if raw_repo is not None else None
        scoped = [
            (_joined_at(issue), issue)
            for issue in issues
            if issue.milestone_title == raw_title
            and (repo_id is None or issue.repo_id == repo_id)
            and _utc(issue.created_at) <= as_of
        ]
        # Close times that can place an issue in a week; None for the others.
        closes = [
            (
                joined,
                _utc(issue.closed_at)
                if issue.closed_at is not None and _utc(issue.closed_at) <= as_of
                else None,
                issue.state.lower() == "closed",
            )
            for joined, issue in scoped
        ]
        points: list[dict[str, Any]] = []
        for _, end in buckets[:-1]:
            inside = [
                (closed_at, is_closed) for joined, closed_at, is_closed in closes if joined <= end
            ]
            if inside:
                points.append(
                    {
                        "week_end": end.isoformat(),
                        "scope": len(inside),
                        "completed": sum(
                            is_closed and closed_at is not None and closed_at <= end
                            for closed_at, is_closed in inside
                        ),
                    }
                )
        present = milestone_completion(
            issues,
            raw_title,
            as_of,
            repo_id=repo_id,
            display_title=display_title,
        ).meta
        points.append(
            {"week_end": as_of.isoformat(), "scope": present["total"], "completed": present["done"]}
        )
        due_on = max(
            (issue.milestone_due_on for _, issue in scoped if issue.milestone_due_on), default=None
        )
        first = min((joined for joined, _ in scoped), default=as_of)
        result.append(
            {
                "milestone": display_title,
                "due_on": due_on.isoformat() if due_on else None,
                "time_elapsed_percent": time_elapsed_percent(first, due_on, as_of, team_zone),
                "undated_closed_n": sum(
                    is_closed and closed_at is None for _, closed_at, is_closed in closes
                ),
                "points": points,
            }
        )
    return result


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
