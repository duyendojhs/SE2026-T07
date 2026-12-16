"""Deterministic team and progress metrics (FR-06, FR-24, issue #39).

Pure computation over stored metadata facts. No DB access, no LLM.
Every metric carries `as_of` and `n`. Samples with `n < 5` are weak
signals. No percentages are produced. Unmerged PRs are censored for
cycle time, never treated as zero (BUILD-CONTRACT I-14). Staleness uses
the explicit `last_activity_at` fact, never the synced `updated_at`
column (I-12). Bot logins never count as members (I-13).
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

WEAK_SIGNAL_MIN_N = 5
DEFAULT_STALE_AFTER_DAYS = 14
DEFAULT_WEEKS = 4


@dataclass(frozen=True)
class PrFact:
    number: int
    state: str
    is_draft: bool
    created_at: datetime
    merged_at: datetime | None = None
    closed_at: datetime | None = None
    last_activity_at: datetime | None = None
    repo_id: str | None = None


@dataclass(frozen=True)
class IssueFact:
    number: int
    state: str
    created_at: datetime
    closed_at: datetime | None = None
    last_activity_at: datetime | None = None
    milestone_title: str | None = None
    milestone_assigned_at: datetime | None = None


@dataclass(frozen=True)
class ReviewFact:
    pr_number: int
    reviewer_login: str
    submitted_at: datetime
    state: str = "APPROVED"
    repo_id: str | None = None

    @property
    def pr_key(self) -> tuple[str | None, int]:
        return (self.repo_id, self.pr_number)


@dataclass(frozen=True)
class MetricResult:
    key: str
    value: float | None
    as_of: datetime
    n: int
    unit: str = "count"
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def weak_signal(self) -> bool:
        return self.n < WEAK_SIGNAL_MIN_N

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "value": self.value,
            "as_of": self.as_of.isoformat(),
            "n": self.n,
            "unit": self.unit,
            "weak_signal": self.weak_signal,
            "meta": dict(self.meta),
        }


def is_bot(login: str | None) -> bool:
    return login is not None and login != "" and login.endswith("[bot]")


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _median(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return float(statistics.median(values))


def _result(
    key: str,
    value: float | None,
    as_of: datetime,
    n: int,
    unit: str = "count",
    meta: dict[str, Any] | None = None,
) -> MetricResult:
    return MetricResult(
        key=key, value=value, as_of=_utc(as_of), n=n, unit=unit, meta=meta or {}
    )


def _week_buckets(as_of: datetime, weeks: int) -> list[tuple[datetime, datetime]]:
    end = _utc(as_of)
    buckets: list[tuple[datetime, datetime]] = []
    for _ in range(max(weeks, 0)):
        start = end - timedelta(days=7)
        buckets.append((start, end))
        end = start
    buckets.reverse()
    return buckets


def cycle_time_hours(prs: Sequence[PrFact], as_of: datetime) -> MetricResult:
    """Median merge cycle time in hours. Unmerged PRs are censored (I-14)."""
    as_of = _utc(as_of)
    hours: list[float] = []
    censored = 0
    for pr in prs:
        if _utc(pr.created_at) > as_of:
            continue
        if pr.merged_at is not None and _utc(pr.merged_at) <= as_of:
            hours.append((_utc(pr.merged_at) - _utc(pr.created_at)).total_seconds() / 3600.0)
        else:
            censored += 1
    return _result(
        "cycle_time_hours",
        _median(hours),
        as_of,
        len(hours),
        unit="hours",
        meta={"censored_n": censored},
    )


def review_latency_hours(
    prs: Sequence[PrFact], reviews: Sequence[ReviewFact], as_of: datetime
) -> MetricResult:
    """Median hours from PR creation to first human review submission."""
    as_of = _utc(as_of)
    first_review: dict[tuple[str | None, int], datetime] = {}
    for review in reviews:
        if is_bot(review.reviewer_login):
            continue
        submitted_at = _utc(review.submitted_at)
        if submitted_at > as_of:
            continue
        key = review.pr_key
        current = first_review.get(key)
        if current is None or submitted_at < current:
            first_review[key] = submitted_at
    hours: list[float] = []
    for pr in prs:
        created_at = _utc(pr.created_at)
        if created_at > as_of:
            continue
        first_submitted = first_review.get((pr.repo_id, pr.number))
        if first_submitted is not None and first_submitted >= created_at:
            hours.append((first_submitted - created_at).total_seconds() / 3600.0)
    return _result(
        "review_latency_hours", _median(hours), as_of, len(hours), unit="hours"
    )


def wip_count(prs: Sequence[PrFact], as_of: datetime) -> MetricResult:
    """Open non-draft PR count at `as_of`. Drafts are reported in meta."""
    as_of = _utc(as_of)
    considered = 0
    wip = 0
    drafts = 0
    for pr in prs:
        if _utc(pr.created_at) > as_of:
            continue
        considered += 1
        if pr.state.lower() != "open":
            continue
        if pr.merged_at is not None and _utc(pr.merged_at) <= as_of:
            continue
        if pr.closed_at is not None and _utc(pr.closed_at) <= as_of:
            continue
        if pr.is_draft:
            drafts += 1
        else:
            wip += 1
    return _result("wip_count", float(wip), as_of, considered, meta={"draft_n": drafts})


def throughput_per_week(prs: Sequence[PrFact], as_of: datetime) -> MetricResult:
    """Merged PR count in the 7 days ending at `as_of`."""
    as_of = _utc(as_of)
    start = as_of - timedelta(days=7)
    merged = sum(
        1
        for pr in prs
        if pr.merged_at is not None and start < _utc(pr.merged_at) <= as_of
    )
    return _result("throughput_per_week", float(merged), as_of, merged, unit="prs/week")


def _is_stale(
    state: str,
    last_activity_at: datetime | None,
    created_at: datetime,
    as_of: datetime,
    stale_after_days: int,
) -> bool:
    if state.lower() != "open":
        return False
    last_activity = _utc(last_activity_at) if last_activity_at is not None else _utc(created_at)
    return last_activity <= as_of - timedelta(days=stale_after_days)


def stale_pr_count(
    prs: Sequence[PrFact], as_of: datetime, stale_after_days: int = DEFAULT_STALE_AFTER_DAYS
) -> MetricResult:
    as_of = _utc(as_of)
    stale = sum(
        1
        for pr in prs
        if _utc(pr.created_at) <= as_of
        and _is_stale(pr.state, pr.last_activity_at, pr.created_at, as_of, stale_after_days)
    )
    return _result(
        "stale_pr_count", float(stale), as_of, len(prs), meta={"stale_after_days": stale_after_days}
    )


def stale_issue_count(
    issues: Sequence[IssueFact],
    as_of: datetime,
    stale_after_days: int = DEFAULT_STALE_AFTER_DAYS,
) -> MetricResult:
    as_of = _utc(as_of)
    stale = sum(
        1
        for issue in issues
        if _utc(issue.created_at) <= as_of
        and _is_stale(
            issue.state, issue.last_activity_at, issue.created_at, as_of, stale_after_days
        )
    )
    return _result(
        "stale_issue_count",
        float(stale),
        as_of,
        len(issues),
        meta={"stale_after_days": stale_after_days},
    )


def review_concentration_hhi(reviews: Sequence[ReviewFact], as_of: datetime) -> MetricResult:
    """HHI over human reviewers. Null only when total human reviews is 0."""
    as_of = _utc(as_of)
    counts: dict[str, int] = {}
    bots_excluded = 0
    for review in reviews:
        if _utc(review.submitted_at) > as_of:
            continue
        if is_bot(review.reviewer_login):
            bots_excluded += 1
            continue
        counts[review.reviewer_login] = counts.get(review.reviewer_login, 0) + 1
    total = sum(counts.values())
    value = sum((count / total) ** 2 for count in counts.values()) if total else None
    return _result(
        "review_concentration_hhi",
        value,
        as_of,
        total,
        unit="index",
        meta={"bot_reviews_excluded": bots_excluded},
    )


def issues_opened_per_week(
    issues: Sequence[IssueFact], as_of: datetime, weeks: int = DEFAULT_WEEKS
) -> list[MetricResult]:
    results: list[MetricResult] = []
    for start, end in _week_buckets(as_of, weeks):
        count = sum(1 for i in issues if start < _utc(i.created_at) <= end)
        results.append(
            _result(
                "issues_opened_per_week",
                float(count),
                end,
                count,
                unit="issues/week",
                meta={"week_start": start.isoformat()},
            )
        )
    return results


def issues_closed_per_week(
    issues: Sequence[IssueFact], as_of: datetime, weeks: int = DEFAULT_WEEKS
) -> list[MetricResult]:
    results: list[MetricResult] = []
    for start, end in _week_buckets(as_of, weeks):
        count = sum(
            1
            for i in issues
            if i.closed_at is not None and start < _utc(i.closed_at) <= end
        )
        results.append(
            _result(
                "issues_closed_per_week",
                float(count),
                end,
                count,
                unit="issues/week",
                meta={"week_start": start.isoformat()},
            )
        )
    return results


def prs_merged_per_week(
    prs: Sequence[PrFact], as_of: datetime, weeks: int = DEFAULT_WEEKS
) -> list[MetricResult]:
    results: list[MetricResult] = []
    for start, end in _week_buckets(as_of, weeks):
        count = sum(
            1
            for pr in prs
            if pr.merged_at is not None and start < _utc(pr.merged_at) <= end
        )
        results.append(
            _result(
                "prs_merged_per_week",
                float(count),
                end,
                count,
                unit="prs/week",
                meta={"week_start": start.isoformat()},
            )
        )
    return results


def milestone_completion(
    issues: Sequence[IssueFact], milestone_title: str, as_of: datetime
) -> MetricResult:
    """Closed/total for one milestone as absolute counts. No percentage."""
    as_of = _utc(as_of)
    scoped = [
        issue
        for issue in issues
        if issue.milestone_title == milestone_title and _utc(issue.created_at) <= as_of
    ]
    done = sum(1 for issue in scoped if issue.state.lower() == "closed")
    value = float(done) if scoped else None
    return _result(
        "milestone_completion",
        value,
        as_of,
        len(scoped),
        unit="issues",
        meta={"done": done, "total": len(scoped), "milestone": milestone_title},
    )


def scope_change(
    issues: Sequence[IssueFact], as_of: datetime, window_days: int = 7
) -> MetricResult:
    """Issues assigned to a milestone inside the window ending at `as_of`."""
    as_of = _utc(as_of)
    start = as_of - timedelta(days=window_days)
    stamped = [i for i in issues if i.milestone_assigned_at is not None]
    count = 0
    for issue in stamped:
        assigned_at = issue.milestone_assigned_at
        if assigned_at is not None and start < _utc(assigned_at) <= as_of:
            count += 1
    return _result(
        "scope_change",
        float(count),
        as_of,
        len(stamped),
        unit="issues",
        meta={"window_days": window_days},
    )


def team_snapshot(
    prs: Sequence[PrFact],
    issues: Sequence[IssueFact],
    reviews: Sequence[ReviewFact],
    as_of: datetime,
) -> list[MetricResult]:
    """All scalar team metrics at one `as_of`. Deterministic for fixed facts."""
    return [
        cycle_time_hours(prs, as_of),
        review_latency_hours(prs, reviews, as_of),
        wip_count(prs, as_of),
        throughput_per_week(prs, as_of),
        stale_pr_count(prs, as_of),
        stale_issue_count(issues, as_of),
        review_concentration_hhi(reviews, as_of),
    ]
