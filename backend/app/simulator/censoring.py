"""Censoring-aware discrete-time Aalen–Johansen transition model.

Durations are represented in elapsed seconds. Administrative censoring is
right-censoring; merge and unmerged close are distinct competing outcomes.
No event mass is extrapolated beyond observed support.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from .models import PRRecord
from .observation import truncate_to_observation

Cause = Literal["review", "merge", "close"]


@dataclass(frozen=True)
class AJCurve:
    causes: tuple[Cause, ...]
    increments: tuple[tuple[float, tuple[tuple[Cause, float], ...]], ...]
    survival: float
    max_support_seconds: float
    n_events: int
    n_censored: int

    def conditional_cif(self, elapsed_seconds: float) -> dict[str, float]:
        """CIF mass strictly after elapsed age, conditional on still at risk."""
        if elapsed_seconds < 0:
            raise ValueError("elapsed age must be non-negative")
        at_risk_survival = 1.0
        accumulated = {cause: 0.0 for cause in self.causes}
        # Reconstruct state survival and cause CIF up to the conditioning age.
        before_by_time = []
        for duration, hazards_at_time in self.increments:
            before_by_time.append((duration, at_risk_survival, dict(accumulated)))
            total_hazard = sum(value for _, value in hazards_at_time)
            for cause, hazard in hazards_at_time:
                accumulated[cause] += at_risk_survival * hazard
            at_risk_survival *= max(0.0, 1.0 - total_hazard)
        survival_at_age = 1.0
        cif_at_age = {cause: 0.0 for cause in self.causes}
        for duration, surv_before, cif_before in before_by_time:
            if duration <= elapsed_seconds:
                hazards_before_age = dict(next(x[1] for x in self.increments if x[0] == duration))
                total_hazard = sum(hazards_before_age.values())
                for cause, hazard in hazards_before_age.items():
                    cif_at_age[cause] += survival_at_age * hazard
                survival_at_age *= max(0.0, 1.0 - total_hazard)
        if survival_at_age <= 0:
            return {cause: 0.0 for cause in self.causes}
        output: dict[str, float] = {cause: 0.0 for cause in self.causes}
        current_survival = survival_at_age
        for duration, future_hazards in self.increments:
            if duration <= elapsed_seconds:
                continue
            hazard_map = dict(future_hazards)
            total_hazard = sum(hazard_map.values())
            for cause, hazard in hazard_map.items():
                output[cause] += current_survival * hazard / survival_at_age
            current_survival *= max(0.0, 1.0 - total_hazard)
        return output

    def sample_residual(
        self, elapsed_seconds: float, rng: random.Random
    ) -> tuple[Cause, float] | None:
        """Sample a supported residual transition or retain the open state."""
        event_masses: list[tuple[Cause, float, float]] = []
        survival_at_age = 1.0
        for duration, hazards_at_time in self.increments:
            if duration <= elapsed_seconds:
                survival_at_age *= max(0.0, 1.0 - sum(v for _, v in hazards_at_time))
        survival = survival_at_age
        for duration, by_cause_tuple in self.increments:
            if duration <= elapsed_seconds:
                continue
            hazard_map = dict(by_cause_tuple)
            for cause, hazard in hazard_map.items():
                event_masses.append(
                    (
                        cause,
                        max(0.0, duration - elapsed_seconds),
                        survival * hazard / max(survival_at_age, 1e-15),
                    )
                )
            survival *= max(0.0, 1.0 - sum(hazard_map.values()))
        event_mass = sum(mass for _, _, mass in event_masses)
        if event_mass <= 0 or rng.random() >= event_mass:
            return None
        target = rng.random() * event_mass
        for cause, residual, mass in event_masses:
            if target <= mass:
                return cause, residual
            target -= mass
        return None


def fit_aj(durations: list[tuple[float, Cause | None]], causes: tuple[Cause, ...]) -> AJCurve:
    """Product-integral AJ curve; events at t precede censor removals at t."""
    if any(duration < 0 for duration, _ in durations):
        raise ValueError("negative duration")
    grouped: dict[float, list[Cause | None]] = {}
    for duration, cause in durations:
        grouped.setdefault(float(duration), []).append(cause)
    risk = len(durations)
    survival = 1.0
    increments: list[tuple[float, tuple[tuple[Cause, float], ...]]] = []
    event_n = censor_n = 0
    for duration in sorted(grouped):
        values = grouped[duration]
        events = {cause: sum(value == cause for value in values) for cause in causes}
        total_events = sum(events.values())
        if total_events:
            if total_events > risk:
                raise ValueError("invalid event risk set")
            by_cause = tuple((cause, events[cause] / risk) for cause in causes if events[cause])
            increments.append((duration, by_cause))
            survival *= 1.0 - total_events / risk
            event_n += total_events
        censor_n += sum(value is None for value in values)
        risk -= len(values)
    return AJCurve(
        causes, tuple(increments), survival, max(grouped, default=0.0), event_n, censor_n
    )


@dataclass(frozen=True)
class MultiStateModel:
    unreviewed: AJCurve
    reviewed: AJCurve
    cutoff: datetime
    fit_n: int
    tenant_id: str | None
    repo_id: str | None

    def forecast(self, arrivals: list[tuple[PRRecord, bool]], *, seed: int) -> list[PRRecord]:
        """Forecast carry-ins (bool=True) plus known new arrivals, with synthetic future events."""
        rng = random.Random(seed)
        output: list[PRRecord] = []
        if self.tenant_id is not None and any(
            row.tenant_id != self.tenant_id for row, _ in arrivals
        ):
            raise ValueError("cross-tenant forecast input rejected")
        if self.repo_id is not None and any(row.repo_id != self.repo_id for row, _ in arrivals):
            raise ValueError("cross-repository forecast input rejected")
        for index, (row, carry_in) in enumerate(arrivals, start=1):
            if carry_in:
                row = truncate_to_observation(row, cutoff=self.cutoff)
            start = self.cutoff if carry_in else row.created_at
            if carry_in and row.first_review_at is not None:
                state = "reviewed"
                age = (self.cutoff - row.first_review_at).total_seconds()
                review_at = row.first_review_at
            else:
                state = "unreviewed"
                age = (self.cutoff - row.created_at).total_seconds() if carry_in else 0.0
                review_at = None
            merged_at = closed_at = None
            transition = self.unreviewed.sample_residual(age, rng)
            if state == "reviewed":
                transition = self.reviewed.sample_residual(age, rng)
            elif transition and transition[0] == "review":
                review_at = start + timedelta(seconds=transition[1])
                state_age = 0.0
                terminal = self.reviewed.sample_residual(state_age, rng)
                if terminal:
                    when = review_at + timedelta(seconds=terminal[1])
                    if terminal[0] == "merge":
                        merged_at = when
                    elif terminal[0] == "close":
                        closed_at = when
            elif transition:
                when = start + timedelta(seconds=transition[1])
                if transition[0] == "merge":
                    merged_at = when
                elif transition[0] == "close":
                    closed_at = when
            output.append(
                PRRecord(
                    tenant_id=row.tenant_id,
                    repo_id=row.repo_id,
                    pr_number=index,
                    created_at=row.created_at,
                    is_draft=row.is_draft,
                    first_review_at=review_at,
                    first_review_is_bot=False,
                    merged_at=merged_at,
                    closed_at=closed_at,
                )
            )
        return output


def fit_multistate(records: list[PRRecord], *, cutoff: datetime) -> MultiStateModel:
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("cutoff must be timezone aware")
    n_durations: list[tuple[float, Cause | None]] = []
    r_durations: list[tuple[float, Cause | None]] = []
    tenants = {r.tenant_id for r in records}
    repositories = {r.repo_id for r in records}
    if len(tenants) > 1:
        raise ValueError("cross-tenant calibration input rejected")
    if len(repositories) > 1:
        raise ValueError("cross-repository calibration input rejected")
    tenant_id = next(iter(tenants), None)
    repo_id = next(iter(repositories), None)
    safe = [truncate_to_observation(r, cutoff=cutoff) for r in records if r.created_at < cutoff]
    for row in safe:
        terminal_time = row.merged_at or row.closed_at
        terminal_cause: Cause | None = (
            "merge" if row.merged_at else "close" if row.closed_at else None
        )
        review = row.first_review_at if not row.is_draft and not row.first_review_is_bot else None
        if review is not None and (terminal_time is None or review <= terminal_time):
            n_durations.append(((review - row.created_at).total_seconds(), "review"))
            if terminal_time is None:
                r_durations.append(((cutoff - review).total_seconds(), None))
            else:
                assert terminal_cause is not None
                r_durations.append(((terminal_time - review).total_seconds(), terminal_cause))
        elif terminal_time is not None:
            assert terminal_cause is not None
            n_durations.append(((terminal_time - row.created_at).total_seconds(), terminal_cause))
        else:
            n_durations.append(((cutoff - row.created_at).total_seconds(), None))
    return MultiStateModel(
        fit_aj(n_durations, ("review", "merge", "close")),
        fit_aj(r_durations, ("merge", "close")),
        cutoff,
        len(safe),
        tenant_id,
        repo_id,
    )
