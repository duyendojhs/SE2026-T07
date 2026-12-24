"""Heap-based DES with deterministic same-time precedence and censoring."""

from __future__ import annotations

import heapq
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import Event, EventType, ObservationWindow, PRRecord


@dataclass(frozen=True)
class SimulationResult:
    tenant_id: str
    window_start: str
    window_end: str
    scenario: str
    metrics: dict[str, float | int | None]
    counts: dict[str, int]
    event_type_counts: dict[str, int]
    weekly: tuple[dict[str, str | float | int], ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "tenant_id": self.tenant_id,
            "window": {"start": self.window_start, "end_exclusive": self.window_end},
            "scenario": self.scenario,
            "metrics": self.metrics,
            "counts": self.counts,
            "event_type_counts": self.event_type_counts,
            "weekly": list(self.weekly),
        }


def validate_records(
    records: Iterable[PRRecord], tenant_id: str, window: ObservationWindow
) -> list[PRRecord]:
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise ValueError("tenant_id must be a non-empty string")
    accepted = list(records)
    seen: set[tuple[str, int]] = set()
    for record in accepted:
        if record.tenant_id != tenant_id:
            raise ValueError("cross-tenant input rejected")
        if record.key in seen:
            raise ValueError(f"duplicate PR identity rejected: {record.repo_id}/{record.pr_number}")
        seen.add(record.key)
        if record.created_at >= window.end:
            raise ValueError("PR arrivals must precede the half-open window end")
        if any(
            terminal is not None and terminal < window.start
            for terminal in (record.merged_at, record.closed_at)
        ):
            raise ValueError("terminal PRs before the observation window are not at risk")
    return accepted


def simulate(
    records: Iterable[PRRecord],
    *,
    tenant_id: str,
    window: ObservationWindow,
    cap_review_24h: bool = False,
) -> SimulationResult:
    """Execute a deterministic run; missing reviews and merges remain missing."""
    rows = validate_records(records, tenant_id, window)
    queue: list[tuple[datetime, int, int, Event]] = []
    sequence = 0

    def schedule(when: datetime, kind: EventType, row: PRRecord | None = None) -> None:
        nonlocal sequence
        event = Event(
            when, kind, sequence, row.repo_id if row else None, row.pr_number if row else None
        )
        heapq.heappush(queue, (*event.heap_key, event))
        sequence += 1

    carry_in_reviewed: set[tuple[str, int]] = set()
    for row in rows:
        row_merge_at: datetime | None = row.merged_at
        arrival = max(row.created_at, window.start)
        reviewed_before_window = (
            row.created_at < window.start
            and row.first_review_at is not None
            and row.first_review_at < window.start
            and not row.first_review_is_bot
            and not row.is_draft
        )
        if reviewed_before_window:
            carry_in_reviewed.add(row.key)
        if (
            cap_review_24h
            and row.created_at < window.start
            and row.created_at + timedelta(hours=24) < window.start
            and not row.is_draft
            and not row.first_review_is_bot
        ):
            carry_in_reviewed.add(row.key)
        schedule(arrival, EventType.PR_ARRIVAL, row)
        if not row.is_draft and row.key not in carry_in_reviewed:
            schedule(arrival, EventType.REVIEW_READY, row)
        if (
            row.first_review_at is not None
            and row.first_review_at >= window.start
            and not row.first_review_is_bot
            and not row.is_draft
            and row.key not in carry_in_reviewed
        ):
            observed = row.first_review_at
            if cap_review_24h and observed < window.end:
                capped_review = max(
                    window.start, min(observed, row.created_at + timedelta(hours=24))
                )
                if (
                    row.merged_at is not None
                    and row.merged_at >= row.first_review_at
                    and capped_review < observed
                ):
                    # The conditional policy preserves the observed post-review
                    # merge delay and moves an already-observed merge with review.
                    row_merge_at = row.merged_at - (observed - capped_review)
                observed = capped_review
            if observed < window.end:
                schedule(observed, EventType.FIRST_REVIEW_SUBMITTED, row)
        if row_merge_at is not None and window.start <= row_merge_at < window.end:
            schedule(row_merge_at, EventType.PR_MERGED, row)
        elif row.closed_at is not None and window.start <= row.closed_at < window.end:
            schedule(row.closed_at, EventType.PR_CLOSED_UNMERGED, row)
    schedule(window.end, EventType.WINDOW_END)

    event_type_counts = {kind.value: 0 for kind in EventType}
    state_by_key: dict[tuple[str, int], str] = {}
    reviewed: dict[tuple[str, int], datetime] = {}
    merged: dict[tuple[str, int], datetime] = {}
    closed: dict[tuple[str, int], datetime] = {}
    while queue:
        _, _, _, event = heapq.heappop(queue)
        event_type_counts[event.event_type.value] += 1
        key = (
            (event.repo_id, event.pr_number)
            if event.repo_id is not None and event.pr_number is not None
            else None
        )
        if event.event_type is EventType.WINDOW_END:
            for pr_key, state in state_by_key.items():
                if state in {"arrived", "review_ready", "reviewed"}:
                    state_by_key[pr_key] = "right_censored"
            continue
        if key is None:
            raise ValueError("PR event is missing repository identity")
        if event.event_type is EventType.PR_ARRIVAL:
            if key in state_by_key:
                raise ValueError("duplicate arrival event rejected")
            state_by_key[key] = "reviewed" if key in carry_in_reviewed else "arrived"
        elif event.event_type is EventType.REVIEW_READY:
            if state_by_key.get(key) != "arrived":
                raise ValueError("invalid REVIEW_READY state transition")
            state_by_key[key] = "review_ready"
        elif event.event_type is EventType.FIRST_REVIEW_SUBMITTED:
            if state_by_key.get(key) not in {"arrived", "review_ready"}:
                raise ValueError("invalid FIRST_REVIEW_SUBMITTED state transition")
            state_by_key[key] = "reviewed"
            reviewed[key] = event.timestamp
        elif event.event_type is EventType.PR_MERGED:
            if state_by_key.get(key) not in {"arrived", "review_ready", "reviewed"}:
                raise ValueError("invalid PR_MERGED state transition")
            state_by_key[key] = "merged"
            merged[key] = event.timestamp
        elif event.event_type is EventType.PR_CLOSED_UNMERGED:
            if state_by_key.get(key) not in {"arrived", "review_ready", "reviewed"}:
                raise ValueError("invalid PR_CLOSED_UNMERGED state transition")
            state_by_key[key] = "closed_unmerged"
            closed[key] = event.timestamp

    eligible = [r for r in rows if not r.is_draft and not r.first_review_is_bot]
    review_hours = [
        (reviewed[r.key] - r.created_at).total_seconds() / 3600
        for r in eligible
        if r.key in reviewed
    ]
    cycle_hours = [
        (merged[r.key] - r.created_at).total_seconds() / 3600 for r in rows if r.key in merged
    ]
    end = window.end
    weekly: list[dict[str, str | float | int]] = []
    cursor = window.start
    while cursor < end:
        bucket_end = min(cursor + timedelta(days=7), end)
        weekly.append(
            {
                "start": cursor.isoformat().replace("+00:00", "Z"),
                "end_exclusive": bucket_end.isoformat().replace("+00:00", "Z"),
                # Mirrors repository throughput's rolling window (as_of - 7d, as_of].
                # The outer observation end remains exclusive, so a merge at window.end is omitted.
                "throughput": sum(
                    1 for r in rows if r.key in merged and cursor <= merged[r.key] < bucket_end
                ),
                "wip_at_end": sum(
                    1
                    for r in rows
                    if r.created_at < bucket_end
                    and not r.is_draft
                    and not (r.key in merged and merged[r.key] < bucket_end)
                    and not (r.key in closed and closed[r.key] < bucket_end)
                ),
            }
        )
        cursor = bucket_end
    observed_review_by_key = {r.key: reviewed[r.key] for r in eligible if r.key in reviewed}
    review_opportunity = [r for r in rows if not r.is_draft and r.created_at >= window.start]
    fully_observed_24h = [
        r for r in review_opportunity if r.created_at + timedelta(hours=24) <= window.end
    ]
    reviewed_within = sum(
        1
        for r in fully_observed_24h
        if r.key in observed_review_by_key
        and (observed_review_by_key[r.key] - r.created_at) <= timedelta(hours=24)
    )
    review_denominator = len(fully_observed_24h)
    metrics: dict[str, float | int | None] = {
        "weekly_pr_throughput_mean": sum(int(x["throughput"]) for x in weekly) / len(weekly)
        if weekly
        else 0.0,
        "median_first_review_latency_hours": _median(review_hours),
        "median_pr_cycle_time_hours": _median(cycle_hours),
        "work_in_progress_mean": sum(int(x["wip_at_end"]) for x in weekly) / len(weekly)
        if weekly
        else 0.0,
        "reviewed_within_24h_pct": (100.0 * reviewed_within / review_denominator)
        if review_denominator
        else None,
    }
    counts = {
        "arrivals": len(rows),
        "reviewed": len(review_hours),
        "merged": len(merged),
        "closed_unmerged": len(closed),
        "review_censored_or_missing": len(eligible) - len(review_hours),
        "cycle_censored": len(rows) - len(merged),
        "draft_excluded": sum(r.is_draft for r in rows),
        "open_right_censored": sum(state == "right_censored" for state in state_by_key.values()),
        "review_24h_complete_n": review_denominator,
        "review_24h_met_n": reviewed_within,
        "review_24h_censored_before_opportunity_n": len(review_opportunity) - review_denominator,
        "observed_review_over_24h_n": sum(hours > 24 for hours in review_hours),
        "bot_review_excluded": sum(
            r.first_review_is_bot and r.first_review_at is not None for r in rows
        ),
        "weekly_buckets": len(weekly),
        "review_sample_n": len(review_hours),
        "cycle_sample_n": len(cycle_hours),
    }
    metrics["weekly_buckets"] = len(weekly)
    metrics["wip_at_window_end"] = sum(
        1
        for r in rows
        if r.created_at < window.end
        and not r.is_draft
        and not (r.key in merged and merged[r.key] < window.end)
        and not (r.key in closed and closed[r.key] < window.end)
    )
    scenario = "review_within_24h" if cap_review_24h else "baseline"
    return SimulationResult(
        tenant_id=tenant_id,
        window_start=window.start.isoformat().replace("+00:00", "Z"),
        window_end=window.end.isoformat().replace("+00:00", "Z"),
        scenario=scenario,
        metrics=metrics,
        counts=counts,
        event_type_counts=event_type_counts,
        weekly=tuple(weekly),
    )


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2
