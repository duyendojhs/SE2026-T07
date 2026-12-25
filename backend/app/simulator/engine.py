"""Stdlib `heapq` discrete-event simulation engine for FR-17 (ADR-007, #72)."""

from __future__ import annotations

import heapq
import random
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.simulator.models import (
    DEFAULT_CAVEATS,
    SIMULATOR_VERSION,
    IntervalEstimate,
    ScenarioMetrics,
    SimPrFact,
    SimReviewFact,
    SimulationResult,
)

PRECEDENCE_ARRIVAL = 0
PRECEDENCE_FIRST_REVIEW = 1
PRECEDENCE_TERMINAL = 2
PRECEDENCE_WINDOW_END = 3

QUALIFYING_REVIEW_STATES: frozenset[str] = frozenset(
    {"APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED"}
)
MAX_RUNS = 2000


@dataclass(frozen=True)
class _NormalizedPr:
    pr_id: str
    created_at: datetime
    first_review_at: datetime | None
    merged_at: datetime | None
    closed_at: datetime | None


def _require_aware_utc(value: datetime, name: str) -> datetime:
    if value.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware (UTC)")
    return value.astimezone(UTC)


def _quantile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    pos = q * (len(ordered) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return round(ordered[lo] + frac * (ordered[hi] - ordered[lo]), 4)


def _interval(values: Sequence[float]) -> IntervalEstimate:
    if not values:
        return IntervalEstimate(median=None, p025=None, p975=None)
    return IntervalEstimate(
        median=_quantile(values, 0.50),
        p025=_quantile(values, 0.025),
        p975=_quantile(values, 0.975),
    )


def prepare_cohort(
    prs: Sequence[SimPrFact],
    reviews: Sequence[SimReviewFact],
    *,
    window_start: datetime,
    window_end: datetime,
) -> tuple[list[_NormalizedPr], dict[str, int]]:
    """Filter PRs and qualifying peer reviews into half-open `[window_start, window_end)`."""
    start = _require_aware_utc(window_start, "window_start")
    end = _require_aware_utc(window_end, "window_end")
    if end <= start:
        raise ValueError("window_end must be strictly after window_start")

    excluded: dict[str, int] = {
        "draft": 0,
        "naive_timestamp": 0,
        "outside_window": 0,
        "invalid_order": 0,
        "duplicate_pr": 0,
        "duplicate_review": 0,
        "non_qualifying_review": 0,
        "post_terminal_review": 0,
    }

    seen_pr_ids: set[str] = set()
    valid_prs: dict[str, tuple[datetime, datetime | None, datetime | None]] = {}
    for pr in prs:
        if pr.pr_id in seen_pr_ids:
            excluded["duplicate_pr"] += 1
            continue
        if pr.created_at.tzinfo is None:
            excluded["naive_timestamp"] += 1
            continue
        if (pr.merged_at is not None and pr.merged_at.tzinfo is None) or (
            pr.closed_at is not None and pr.closed_at.tzinfo is None
        ):
            excluded["naive_timestamp"] += 1
            continue
        created = pr.created_at.astimezone(UTC)
        if created < start or created >= end:
            excluded["outside_window"] += 1
            continue
        if pr.is_draft:
            excluded["draft"] += 1
            continue
        merged = pr.merged_at.astimezone(UTC) if pr.merged_at is not None else None
        closed = pr.closed_at.astimezone(UTC) if pr.closed_at is not None else None
        if (merged is not None and merged < created) or (closed is not None and closed < created):
            excluded["invalid_order"] += 1
            continue
        seen_pr_ids.add(pr.pr_id)
        valid_prs[pr.pr_id] = (created, merged, closed)

    seen_review_keys: set[tuple[str, str]] = set()
    first_review_by_pr: dict[str, datetime] = {}
    for review in reviews:
        if review.submitted_at.tzinfo is None:
            excluded["naive_timestamp"] += 1
            continue
        if review.is_bot or review.is_self_reply:
            excluded["non_qualifying_review"] += 1
            continue
        if review.state.upper() not in QUALIFYING_REVIEW_STATES:
            excluded["non_qualifying_review"] += 1
            continue
        if review.event_id is not None:
            dedupe_key = (review.pr_id, review.event_id)
            if dedupe_key in seen_review_keys:
                excluded["duplicate_review"] += 1
                continue
            seen_review_keys.add(dedupe_key)
        pr_times = valid_prs.get(review.pr_id)
        if pr_times is None:
            continue
        created, merged, closed = pr_times
        submitted = review.submitted_at.astimezone(UTC)
        if submitted < created:
            excluded["invalid_order"] += 1
            continue
        if submitted >= end:
            excluded["outside_window"] += 1
            continue
        terminal = merged or closed
        if terminal is not None and submitted > terminal:
            excluded["post_terminal_review"] += 1
            continue
        current_first = first_review_by_pr.get(review.pr_id)
        if current_first is None or submitted < current_first:
            first_review_by_pr[review.pr_id] = submitted

    cohort = [
        _NormalizedPr(
            pr_id=pr_id,
            created_at=created,
            first_review_at=first_review_by_pr.get(pr_id),
            merged_at=merged,
            closed_at=closed,
        )
        for pr_id, (created, merged, closed) in sorted(
            valid_prs.items(), key=lambda pair: (pair[1][0], pair[0])
        )
    ]
    return cohort, excluded


def _run_event_queue(
    cohort: Sequence[_NormalizedPr],
    *,
    window_start: datetime,
    window_end: datetime,
    policy_cap_hours: float | None = None,
) -> ScenarioMetrics:
    """Execute deterministic `heapq` event loop over `[window_start, window_end)`."""
    start = _require_aware_utc(window_start, "window_start")
    end = _require_aware_utc(window_end, "window_end")
    cap_delta = timedelta(hours=policy_cap_hours) if policy_cap_hours is not None else None

    # Heap entries: (timestamp, precedence, insertion_seq, kind, pr_id)
    heap: list[tuple[datetime, int, int, str, str]] = []
    seq = 0
    for pr in cohort:
        seq += 1
        heapq.heappush(heap, (pr.created_at, PRECEDENCE_ARRIVAL, seq, "PR_ARRIVAL", pr.pr_id))

        effective_review = pr.first_review_at
        effective_merged = pr.merged_at
        effective_closed = pr.closed_at
        if cap_delta is not None and effective_review is not None:
            baseline_wait = effective_review - pr.created_at
            capped_wait = min(baseline_wait, cap_delta)
            shift = baseline_wait - capped_wait
            effective_review = pr.created_at + capped_wait
            if effective_merged is not None and shift > timedelta(0):
                # Preserve empirical post-first-review-to-merge delay (ADR-007).
                effective_merged = effective_merged - shift
            if effective_closed is not None and shift > timedelta(0):
                effective_closed = effective_closed - shift

        if effective_review is not None and effective_review < end:
            seq += 1
            heapq.heappush(
                heap,
                (
                    effective_review,
                    PRECEDENCE_FIRST_REVIEW,
                    seq,
                    "FIRST_REVIEW_SUBMITTED",
                    pr.pr_id,
                ),
            )
        if effective_merged is not None and effective_merged < end:
            seq += 1
            heapq.heappush(
                heap, (effective_merged, PRECEDENCE_TERMINAL, seq, "PR_MERGED", pr.pr_id)
            )
        elif effective_closed is not None and effective_closed < end:
            seq += 1
            heapq.heappush(
                heap,
                (effective_closed, PRECEDENCE_TERMINAL, seq, "PR_CLOSED_UNMERGED", pr.pr_id),
            )

    seq += 1
    heapq.heappush(heap, (end, PRECEDENCE_WINDOW_END, seq, "WINDOW_END", ""))

    arrived_at: dict[str, datetime] = {}
    reviewed_at: dict[str, datetime] = {}
    open_prs: set[str] = set()
    cycle_hours: list[float] = []
    review_hours: list[float] = []
    merged_count = 0

    while heap:
        ts, _prec, _seq, kind, pr_id = heapq.heappop(heap)
        if kind == "WINDOW_END":
            break
        if kind == "PR_ARRIVAL":
            arrived_at[pr_id] = ts
            open_prs.add(pr_id)
        elif kind == "FIRST_REVIEW_SUBMITTED":
            if pr_id in arrived_at and pr_id not in reviewed_at:
                reviewed_at[pr_id] = ts
                review_hours.append((ts - arrived_at[pr_id]).total_seconds() / 3600.0)
        elif kind == "PR_MERGED":
            if pr_id in arrived_at:
                open_prs.discard(pr_id)
                merged_count += 1
                cycle_hours.append((ts - arrived_at[pr_id]).total_seconds() / 3600.0)
        elif kind == "PR_CLOSED_UNMERGED":
            open_prs.discard(pr_id)

    total_prs = len(arrived_at)
    window_weeks = max((end - start).total_seconds() / (7 * 86400.0), 1e-9)
    eligible_24h = 0
    within_24h = 0
    censored_24h = 0
    for pr_id, created in arrived_at.items():
        rev = reviewed_at.get(pr_id)
        if rev is not None and (rev - created).total_seconds() <= 24.0 * 3600.0:
            eligible_24h += 1
            within_24h += 1
        elif (end - created).total_seconds() >= 24.0 * 3600.0:
            eligible_24h += 1
        else:
            censored_24h += 1

    return ScenarioMetrics(
        throughput_per_week=round(merged_count / window_weeks, 4),
        median_review_latency_hours=(
            round(float(statistics.median(review_hours)), 4) if review_hours else None
        ),
        median_cycle_time_hours=(
            round(float(statistics.median(cycle_hours)), 4) if cycle_hours else None
        ),
        wip_at_window_end=len(open_prs),
        reviewed_within_24h_rate=(
            round(within_24h / eligible_24h, 4) if eligible_24h > 0 else None
        ),
        n_prs=total_prs,
        n_reviewed=len(review_hours),
        n_merged=merged_count,
        n_censored_cycle=total_prs - merged_count,
        n_censored_review=total_prs - len(review_hours),
        n_eligible_24h=eligible_24h,
        n_censored_24h=censored_24h,
    )


def replay_cohort(
    prs: Sequence[SimPrFact],
    reviews: Sequence[SimReviewFact],
    *,
    window_start: datetime,
    window_end: datetime,
    policy_cap_hours: float | None = None,
) -> tuple[ScenarioMetrics, dict[str, int]]:
    """Run one deterministic `heapq` replay over `[window_start, window_end)`."""
    cohort, excluded = prepare_cohort(
        prs, reviews, window_start=window_start, window_end=window_end
    )
    metrics = _run_event_queue(
        cohort,
        window_start=window_start,
        window_end=window_end,
        policy_cap_hours=policy_cap_hours,
    )
    return metrics, excluded


def _calibrate_empirical_samples(
    cohort: Sequence[_NormalizedPr],
    *,
    window_start: datetime,
    window_end: datetime,
) -> tuple[list[float], list[tuple[float | None, float | None, float | None]]]:
    """Extract empirical inter-arrival gaps (seconds) and PR lifecycle tuples.

    Each lifecycle tuple is `(review_wait_sec | None, post_review_merge_sec | None,
    direct_merge_sec | None)` preserving censoring when unreviewed or unmerged.
    """
    if not cohort:
        return [], []
    ordered = sorted(cohort, key=lambda pr: (pr.created_at, pr.pr_id))
    window_sec = (window_end - window_start).total_seconds()
    gaps: list[float] = []
    for idx in range(1, len(ordered)):
        gap = (ordered[idx].created_at - ordered[idx - 1].created_at).total_seconds()
        if gap >= 0:
            gaps.append(gap)
    if not gaps:
        # Single-PR fallback: mean arrival spacing across window.
        gaps.append(window_sec / max(len(ordered), 1))

    lifecycles: list[tuple[float | None, float | None, float | None]] = []
    for pr in ordered:
        review_wait: float | None = None
        post_merge: float | None = None
        direct_merge: float | None = None
        if pr.first_review_at is not None:
            review_wait = max(0.0, (pr.first_review_at - pr.created_at).total_seconds())
            if pr.merged_at is not None and pr.merged_at >= pr.first_review_at:
                post_merge = (pr.merged_at - pr.first_review_at).total_seconds()
        elif pr.merged_at is not None and pr.merged_at >= pr.created_at:
            direct_merge = (pr.merged_at - pr.created_at).total_seconds()
        lifecycles.append((review_wait, post_merge, direct_merge))
    return gaps, lifecycles


def _sample_cohort(
    rng: random.Random,
    gaps: Sequence[float],
    lifecycles: Sequence[tuple[float | None, float | None, float | None]],
    *,
    window_start: datetime,
    window_end: datetime,
) -> list[_NormalizedPr]:
    if not gaps or not lifecycles:
        return []
    window_sec = (window_end - window_start).total_seconds()
    positive_gaps = [g for g in gaps if g > 0]
    min_step = min(positive_gaps) if positive_gaps else window_sec / max(len(lifecycles), 1)
    max_arrivals = max(len(lifecycles) * 4, 200)
    sampled: list[_NormalizedPr] = []
    # Start from an offset sampled inside one inter-arrival gap so window start is unbiased.
    cursor = rng.uniform(0.0, min(rng.choice(gaps), window_sec)) if positive_gaps else 0.0
    idx = 0
    while cursor < window_sec and idx < max_arrivals:
        created = window_start + timedelta(seconds=cursor)
        review_wait, post_merge, direct_merge = rng.choice(lifecycles)
        first_review = created + timedelta(seconds=review_wait) if review_wait is not None else None
        merged: datetime | None = None
        if first_review is not None and post_merge is not None:
            merged = first_review + timedelta(seconds=post_merge)
        elif direct_merge is not None:
            merged = created + timedelta(seconds=direct_merge)
        idx += 1
        sampled.append(
            _NormalizedPr(
                pr_id=f"sim-{idx}",
                created_at=created,
                first_review_at=first_review,
                merged_at=merged,
                closed_at=None,
            )
        )
        step = rng.choice(gaps)
        cursor += step if step > 0 else min_step
    return sampled


def run_review_24h_simulation(
    prs: Sequence[SimPrFact],
    reviews: Sequence[SimReviewFact],
    *,
    window_start: datetime,
    window_end: datetime,
    seed: int = 42,
    runs: int = 1000,
    policy_cap_hours: float = 24.0,
    calibration_mode: str = "historical",
) -> SimulationResult:
    """Run paired baseline vs <=24h review-policy DES with common random numbers."""
    start = _require_aware_utc(window_start, "window_start")
    end = _require_aware_utc(window_end, "window_end")
    if runs < 1 or runs > MAX_RUNS:
        raise ValueError(f"runs must be between 1 and {MAX_RUNS}")
    if policy_cap_hours <= 0:
        raise ValueError("policy_cap_hours must be positive")

    cohort, excluded = prepare_cohort(prs, reviews, window_start=start, window_end=end)
    observed_replay = _run_event_queue(cohort, window_start=start, window_end=end)
    policy_replay = _run_event_queue(
        cohort,
        window_start=start,
        window_end=end,
        policy_cap_hours=policy_cap_hours,
    )

    gaps, lifecycles = _calibrate_empirical_samples(cohort, window_start=start, window_end=end)
    rng = random.Random(seed)

    metric_names = (
        "throughput_per_week",
        "median_review_latency_hours",
        "median_cycle_time_hours",
        "wip_at_window_end",
        "reviewed_within_24h_rate",
    )
    base_samples: dict[str, list[float]] = {name: [] for name in metric_names}
    pol_samples: dict[str, list[float]] = {name: [] for name in metric_names}
    delta_samples: dict[str, list[float]] = {name: [] for name in metric_names}

    if gaps and lifecycles:
        for _ in range(runs):
            sim_cohort = _sample_cohort(rng, gaps, lifecycles, window_start=start, window_end=end)
            base_m = _run_event_queue(sim_cohort, window_start=start, window_end=end)
            pol_m = _run_event_queue(
                sim_cohort,
                window_start=start,
                window_end=end,
                policy_cap_hours=policy_cap_hours,
            )
            for name in metric_names:
                bv = getattr(base_m, name)
                pv = getattr(pol_m, name)
                if bv is not None:
                    base_samples[name].append(float(bv))
                if pv is not None:
                    pol_samples[name].append(float(pv))
                if bv is not None and pv is not None:
                    delta_samples[name].append(float(pv) - float(bv))

    return SimulationResult(
        simulator_version=SIMULATOR_VERSION,
        calibration_mode=calibration_mode,
        window_start=start,
        window_end=end,
        seed=seed,
        runs=runs,
        policy_cap_hours=policy_cap_hours,
        observed_replay=observed_replay,
        policy_replay=policy_replay,
        baseline_intervals={k: _interval(v) for k, v in base_samples.items()},
        policy_intervals={k: _interval(v) for k, v in pol_samples.items()},
        paired_delta_intervals={k: _interval(v) for k, v in delta_samples.items()},
        excluded_counts=excluded,
        caveats=DEFAULT_CAVEATS,
    )
