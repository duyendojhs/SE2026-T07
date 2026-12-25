"""Immutable metadata inputs and team-aggregate outputs for FR-17 DES (ADR-007)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.github.allowed_endpoints import BANNED_KEYS

SIMULATOR_VERSION = "1.0.0"

FORBIDDEN_SIMULATOR_KEYS: frozenset[str] = frozenset(
    {
        *BANNED_KEYS,
        "content",
        "source_code",
        "comment_body",
        "commit_message",
        "file_content",
    }
)

DEFAULT_CAVEATS: tuple[str, ...] = (
    "Conditional team-level discrete-event scenario, not ML prediction or causal proof.",
    "Uses PR created_at as a review-ready proxy for non-draft PRs; historical draft transitions are unavailable.",
    "Reviewer capacity queues, working hours, effort, and task complexity are not modeled.",
    "Assumes post-first-review-to-merge delay distribution is unchanged under the 24-hour review policy.",
    "Small-team N=1 history can be dominated by deadline bursts; interpret intervals cautiously.",
)


@dataclass(frozen=True)
class SimPrFact:
    """Minimal allowlisted PR lifecycle metadata for simulation."""

    pr_id: str
    created_at: datetime
    is_draft: bool = False
    merged_at: datetime | None = None
    closed_at: datetime | None = None


@dataclass(frozen=True)
class SimReviewFact:
    """Minimal allowlisted review submission metadata (no reviewer identity)."""

    pr_id: str
    submitted_at: datetime
    is_bot: bool = False
    is_self_reply: bool = False
    state: str = "COMMENTED"
    event_id: str | None = None


@dataclass(frozen=True)
class IntervalEstimate:
    """Empirical median and 95% simulation interval (2.5th to 97.5th percentile)."""

    median: float | None
    p025: float | None
    p975: float | None

    def to_dict(self) -> dict[str, float | None]:
        return {
            "median": self.median,
            "p025": self.p025,
            "p975": self.p975,
        }


@dataclass(frozen=True)
class ScenarioMetrics:
    """Deterministic team-level metrics for one cohort replay."""

    throughput_per_week: float
    median_review_latency_hours: float | None
    median_cycle_time_hours: float | None
    wip_at_window_end: int
    reviewed_within_24h_rate: float | None
    n_prs: int
    n_reviewed: int
    n_merged: int
    n_censored_cycle: int
    n_censored_review: int
    n_eligible_24h: int
    n_censored_24h: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "throughput_per_week": self.throughput_per_week,
            "median_review_latency_hours": self.median_review_latency_hours,
            "median_cycle_time_hours": self.median_cycle_time_hours,
            "wip_at_window_end": self.wip_at_window_end,
            "reviewed_within_24h_rate": self.reviewed_within_24h_rate,
            "n_prs": self.n_prs,
            "n_reviewed": self.n_reviewed,
            "n_merged": self.n_merged,
            "n_censored_cycle": self.n_censored_cycle,
            "n_censored_review": self.n_censored_review,
            "n_eligible_24h": self.n_eligible_24h,
            "n_censored_24h": self.n_censored_24h,
        }


@dataclass(frozen=True)
class SimulationResult:
    """Team-level paired baseline vs review-cap DES output (zero member identities)."""

    simulator_version: str
    calibration_mode: str
    window_start: datetime
    window_end: datetime
    seed: int
    runs: int
    policy_cap_hours: float
    observed_replay: ScenarioMetrics
    policy_replay: ScenarioMetrics
    baseline_intervals: Mapping[str, IntervalEstimate]
    policy_intervals: Mapping[str, IntervalEstimate]
    paired_delta_intervals: Mapping[str, IntervalEstimate]
    excluded_counts: Mapping[str, int]
    caveats: tuple[str, ...] = field(default_factory=lambda: DEFAULT_CAVEATS)

    def to_dict(self) -> dict[str, Any]:
        return {
            "simulator_version": self.simulator_version,
            "calibration_mode": self.calibration_mode,
            "window_start": self.window_start.astimezone(UTC).isoformat(),
            "window_end": self.window_end.astimezone(UTC).isoformat(),
            "seed": self.seed,
            "runs": self.runs,
            "policy_cap_hours": self.policy_cap_hours,
            "interval_label": "95% simulation interval (p2.5-p97.5)",
            "observed_replay": self.observed_replay.to_dict(),
            "policy_replay": self.policy_replay.to_dict(),
            "baseline_intervals": {k: v.to_dict() for k, v in self.baseline_intervals.items()},
            "policy_intervals": {k: v.to_dict() for k, v in self.policy_intervals.items()},
            "paired_delta_intervals": {
                k: v.to_dict() for k, v in self.paired_delta_intervals.items()
            },
            "excluded_counts": dict(self.excluded_counts),
            "caveats": list(self.caveats),
        }


@dataclass(frozen=True)
class BacktestMetricError:
    """Zero-safe MAPE + MAE + simulation interval for one backtested metric."""

    metric: str
    unit: str
    valid_n: int
    excluded_zero_n: int
    mape_percent: float | None
    mae: float | None
    observed_mean: float | None
    forecast_interval: IntervalEstimate

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "unit": self.unit,
            "valid_n": self.valid_n,
            "excluded_zero_n": self.excluded_zero_n,
            "mape_percent": self.mape_percent,
            "mae": self.mae,
            "observed_mean": self.observed_mean,
            "forecast_interval": self.forecast_interval.to_dict(),
        }


@dataclass(frozen=True)
class BacktestResult:
    """Chronological holdout or synthetic backtest output (ADR-007, D-16)."""

    simulator_version: str
    calibration_mode: str
    fit_start: datetime
    fit_end: datetime
    eval_start: datetime
    eval_end: datetime
    seed: int
    runs: int
    metrics: Mapping[str, BacktestMetricError]
    fit_excluded_counts: Mapping[str, int]
    eval_excluded_counts: Mapping[str, int]
    caveats: tuple[str, ...] = field(default_factory=lambda: DEFAULT_CAVEATS)

    def to_dict(self) -> dict[str, Any]:
        return {
            "simulator_version": self.simulator_version,
            "calibration_mode": self.calibration_mode,
            "fit_start": self.fit_start.astimezone(UTC).isoformat(),
            "fit_end": self.fit_end.astimezone(UTC).isoformat(),
            "eval_start": self.eval_start.astimezone(UTC).isoformat(),
            "eval_end": self.eval_end.astimezone(UTC).isoformat(),
            "seed": self.seed,
            "runs": self.runs,
            "metrics": {k: v.to_dict() for k, v in self.metrics.items()},
            "fit_excluded_counts": dict(self.fit_excluded_counts),
            "eval_excluded_counts": dict(self.eval_excluded_counts),
            "caveats": list(self.caveats),
        }


def _assert_no_forbidden_keys(payload: Any) -> None:
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            if str(key).lower() in FORBIDDEN_SIMULATOR_KEYS:
                raise ValueError(f"forbidden source/content field in simulator input: {key}")
            _assert_no_forbidden_keys(value)
    elif isinstance(payload, list):
        for item in payload:
            _assert_no_forbidden_keys(item)


def _parse_aware_dt(value: Any, *, field_name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
    elif isinstance(value, datetime):
        parsed = value
    else:
        raise TypeError(f"invalid timestamp for {field_name}")
    if parsed.tzinfo is None:
        raise ValueError(f"naive timestamp rejected for {field_name}; UTC timezone required")
    return parsed.astimezone(UTC)


def validate_simulator_inputs(
    raw_prs: Sequence[Mapping[str, Any]],
    raw_reviews: Sequence[Mapping[str, Any]],
) -> tuple[list[SimPrFact], list[SimReviewFact]]:
    """Validate allowlisted metadata dicts and reject forbidden content fields."""
    prs: list[SimPrFact] = []
    for item in raw_prs:
        _assert_no_forbidden_keys(item)
        created_at = _parse_aware_dt(item.get("created_at"), field_name="created_at")
        if created_at is None:
            raise ValueError("missing required created_at timestamp")
        prs.append(
            SimPrFact(
                pr_id=str(item["pr_id"]),
                created_at=created_at,
                is_draft=bool(item.get("is_draft", False)),
                merged_at=_parse_aware_dt(item.get("merged_at"), field_name="merged_at"),
                closed_at=_parse_aware_dt(item.get("closed_at"), field_name="closed_at"),
            )
        )

    reviews: list[SimReviewFact] = []
    for item in raw_reviews:
        _assert_no_forbidden_keys(item)
        submitted_at = _parse_aware_dt(item.get("submitted_at"), field_name="submitted_at")
        if submitted_at is None:
            raise ValueError("missing required submitted_at timestamp")
        event_id = item.get("event_id")
        reviews.append(
            SimReviewFact(
                pr_id=str(item["pr_id"]),
                submitted_at=submitted_at,
                is_bot=bool(item.get("is_bot", False)),
                is_self_reply=bool(item.get("is_self_reply", False)),
                state=str(item.get("state") or "COMMENTED"),
                event_id=str(event_id) if event_id is not None else None,
            )
        )
    return prs, reviews
