"""Milestone forecast by Monte Carlo simulation (FR-27, issue #60).

Forecasts are probability intervals, never promised dates. Weekly
close counts are resampled from observed history with a fixed seed,
so identical inputs reproduce identical outputs. Below 6 weeks of
history the result is a weak signal with no interval. An empty
milestone reports not-applicable and never divides by zero.
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

MIN_WEEKS_FOR_FORECAST = 6
DEFAULT_RUNS = 1000
DEFAULT_SEED = 20261210
MAX_SIMULATION_WEEKS = 520


@dataclass(frozen=True)
class ForecastResult:
    status: str
    as_of: datetime
    remaining: int | None
    weeks_of_data: int
    runs: int
    seed: int
    p50_weeks: float | None = None
    p80_weeks: float | None = None
    prob_finish_by_deadline: float | None = None
    finished_fraction: float | None = None
    median_weekly_closes: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "as_of": self.as_of.isoformat(),
            "remaining": self.remaining,
            "weeks_of_data": self.weeks_of_data,
            "runs": self.runs,
            "seed": self.seed,
            "p50_weeks": self.p50_weeks,
            "p80_weeks": self.p80_weeks,
            "prob_finish_by_deadline": self.prob_finish_by_deadline,
            "finished_fraction": self.finished_fraction,
            "median_weekly_closes": self.median_weekly_closes,
            "meta": dict(self.meta),
        }


def _total_run_percentile(
    sorted_finished: Sequence[float], total_runs: int, fraction: float
) -> float | None:
    """Return the quantile across all ``total_runs`` where unfinished runs are +inf."""
    if total_runs <= 0:
        return None
    index = min(total_runs - 1, max(0, int(fraction * total_runs)))
    if index >= len(sorted_finished):
        return None
    return float(sorted_finished[index])


def forecast_milestone(
    weekly_closes: Sequence[int],
    remaining: int | None,
    as_of: datetime,
    *,
    deadline: datetime | None = None,
    runs: int = DEFAULT_RUNS,
    seed: int = DEFAULT_SEED,
) -> ForecastResult:
    """Simulate weeks to close `remaining` issues from weekly history.

    `remaining=None` means the milestone scope is unknown or empty:
    the result is not-applicable. `remaining=0` means already complete.
    """
    history = [max(0, int(count)) for count in weekly_closes]
    median_closes = float(statistics.median(history)) if history else None

    def make(status: str, **extra: Any) -> ForecastResult:
        return ForecastResult(
            status=status,
            as_of=as_of,
            remaining=remaining,
            weeks_of_data=len(history),
            runs=runs,
            seed=seed,
            median_weekly_closes=median_closes,
            **extra,
        )

    if remaining is None:
        return make("not_applicable")
    if remaining <= 0:
        return make(
            "complete",
            p50_weeks=0.0,
            p80_weeks=0.0,
            prob_finish_by_deadline=1.0,
            finished_fraction=1.0,
        )
    if len(history) < MIN_WEEKS_FOR_FORECAST:
        return make("weak_signal")

    rng = random.Random(seed)
    weeks_needed: list[float] = []
    finished = 0
    deadline_weeks: float | None = None
    if deadline is not None:
        deadline_weeks = max(0.0, (deadline - as_of).total_seconds() / (7 * 86400))
    within_deadline = 0
    for _ in range(runs):
        cumulative = 0
        weeks = MAX_SIMULATION_WEEKS
        for week in range(1, MAX_SIMULATION_WEEKS + 1):
            cumulative += rng.choice(history)
            if cumulative >= remaining:
                weeks = week
                break
        if weeks < MAX_SIMULATION_WEEKS:
            finished += 1
            weeks_needed.append(float(weeks))
            if deadline_weeks is not None and weeks <= deadline_weeks:
                within_deadline += 1

    weeks_needed.sort()
    prob: float | None = None
    if deadline_weeks is not None:
        prob = within_deadline / runs if runs else 0.0
    return make(
        "ok",
        p50_weeks=_total_run_percentile(weeks_needed, runs, 0.50),
        p80_weeks=_total_run_percentile(weeks_needed, runs, 0.80),
        prob_finish_by_deadline=prob,
        finished_fraction=finished / runs if runs else 0.0,
        meta={"deadline_weeks": deadline_weeks},
    )
