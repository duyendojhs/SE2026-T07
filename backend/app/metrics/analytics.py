"""Team analytics over a window of weeks for the dashboard (#318).

Pure computation: metadata facts in, JSON-ready values out. No database and
no clock. Weeks are the 7-day buckets of the weekly series, ending at
`as_of`.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.metrics.service import (
    IssueFact,
    PrFact,
    ReviewFact,
    _median,
    _week_buckets,
    first_review_waits,
    issues_closed_per_week,
    issues_opened_per_week,
    prs_merged_per_week,
)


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
        hours = [wait for reviewed_at, wait in waits if start < reviewed_at <= end]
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
