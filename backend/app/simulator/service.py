"""Synthetic-only orchestration for conditional, paired scenario runs.

No database or network access belongs in this module. Historical calibration is
intentionally unavailable until D-16 and ADR-007 decisions are approved.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any

from .censoring import fit_multistate
from .core import simulate
from .metrics import error_metrics, percentile
from .models import ObservationWindow, PRRecord

SIMULATOR_VERSION = "method-c-v1"
FIXTURE_ID = "synthetic-known-outcomes-v1"
LIMITATIONS = [
    "Hypothetical team-level scenario, not a prediction of actual performance.",
    "Reviewer capacity and resource contention are not modeled.",
    "The simulation does not establish causal effects.",
    "Historical calibration can be unavailable until governance decisions are approved.",
    "Conditional simulation intervals are not calibrated prediction intervals.",
    "Method C V3 empirical predictive coverage was 82.9%; the predictive coverage criterion failed.",
]


def _synthetic_records(seed: int, n: int = 48) -> list[PRRecord]:
    """Create seeded metadata-only histories with independent deterministic truth."""
    rng = random.Random(seed)
    origin = datetime(2025, 1, 1, tzinfo=UTC)
    rows: list[PRRecord] = []
    for number in range(1, n + 1):
        created = origin + timedelta(days=number * 2)
        review_delay = timedelta(hours=rng.choice([8, 18, 30, 54, 96, 168]))
        review_at = created + review_delay if number % 9 else None
        terminal_at = None
        merged = number % 4 != 0
        if merged:
            terminal_at = created + review_delay + timedelta(days=rng.choice([1, 2, 5]))
        elif number % 3 == 0:
            terminal_at = created + timedelta(days=14)
        rows.append(
            PRRecord(
                tenant_id="synthetic-tenant",
                repo_id="synthetic-repository",
                pr_number=number,
                created_at=created,
                first_review_at=review_at,
                merged_at=terminal_at if merged else None,
                closed_at=terminal_at if not merged and number % 3 == 0 else None,
            )
        )
    return rows


def _interval(values: list[float]) -> dict[str, float | None | int]:
    return {
        "median": percentile(values, 50),
        "p025": percentile(values, 2.5),
        "p975": percentile(values, 97.5),
        "n": len(values),
    }


def run_synthetic_scenario(*, seed: int, replications: int = 100, weeks: int = 8) -> dict[str, Any]:
    """Run paired seeded Method C scenarios against registered synthetic histories."""
    if not 0 <= seed <= 2**31 - 1:
        raise ValueError("seed must be between 0 and 2147483647")
    if not 10 <= replications <= 500:
        raise ValueError("replications must be between 10 and 500")
    if not 2 <= weeks <= 12:
        raise ValueError("weeks must be between 2 and 12")
    start = datetime(2025, 8, 1, tzinfo=UTC)
    end = start + timedelta(weeks=weeks)
    cutoff = start
    calibration = _synthetic_records(seed)
    model = fit_multistate(calibration, cutoff=cutoff)
    arrivals = [
        (
            PRRecord(
                "synthetic-tenant",
                "synthetic-repository",
                1000 + i,
                start + timedelta(days=i * weeks * 7 / 12),
            ),
            False,
        )
        for i in range(12)
    ]
    window = ObservationWindow(start, end)
    baseline: list[dict[str, float | int | None]] = []
    scenario: list[dict[str, float | int | None]] = []
    baseline_counts: list[dict[str, int]] = []
    scenario_counts: list[dict[str, int]] = []
    for index in range(replications):
        forecast = model.forecast(arrivals, seed=seed + index)
        before = simulate(forecast, tenant_id="synthetic-tenant", window=window)
        after = simulate(forecast, tenant_id="synthetic-tenant", window=window, cap_review_24h=True)
        baseline.append(before.metrics)
        scenario.append(after.metrics)
        baseline_counts.append(before.counts)
        scenario_counts.append(after.counts)
    keys = (
        "weekly_pr_throughput_mean",
        "work_in_progress_mean",
        "median_first_review_latency_hours",
        "median_pr_cycle_time_hours",
        "reviewed_within_24h_pct",
    )
    metrics: dict[str, Any] = {}
    for key in keys:
        b: list[float] = []
        s: list[float] = []
        delta: list[float] = []
        for baseline_row, scenario_row in zip(baseline, scenario, strict=True):
            baseline_value = baseline_row.get(key)
            scenario_value = scenario_row.get(key)
            if baseline_value is not None:
                b.append(float(baseline_value))
            if scenario_value is not None:
                s.append(float(scenario_value))
            if baseline_value is not None and scenario_value is not None:
                delta.append(float(scenario_value) - float(baseline_value))
        metrics[key] = {
            "baseline": _interval(b),
            "scenario": _interval(s),
            "paired_delta": _interval(delta),
            "interval_kind": "conditional_simulation",
            "calibrated_prediction_interval": False,
        }
    return {
        "status": "available",
        "simulator_version": SIMULATOR_VERSION,
        "scenario_definition": "cap first review latency at 24 elapsed hours",
        "calibration": {
            "mode": "synthetic",
            "source": FIXTURE_ID,
            "fit_n": model.fit_n,
            "future_data_excluded": True,
        },
        "seed": seed,
        "replications": replications,
        "pairing": "same forecast stream per replication",
        "metrics": metrics,
        "counts": {
            "synthetic_fit_prs": model.fit_n,
            "simulated_arrivals": len(arrivals),
            "replications": replications,
            "baseline_censored_total": sum(c["open_right_censored"] for c in baseline_counts),
            "scenario_censored_total": sum(c["open_right_censored"] for c in scenario_counts),
            "excluded_draft_total": sum(c["draft_excluded"] for c in baseline_counts),
        },
        "limitations": LIMITATIONS,
        "disclosures": {
            "hypothetical_not_prediction": True,
            "reviewer_capacity_not_modelled": True,
            "causal_effect_not_established": True,
            "conditional_interval_not_calibrated": True,
            "method_c_v3_empirical_coverage": 0.829,
            "predictive_coverage_research_gate_passed": False,
        },
    }


def run_backtest(*, seed: int, replications: int = 100) -> dict[str, Any]:
    """Evaluate a deterministic synthetic holdout against frozen known outcomes."""
    result = run_synthetic_scenario(seed=seed, replications=replications, weeks=8)
    truth = {
        "weekly_throughput": [1.0, 2.0, 2.0, 3.0],
        "median_first_review_latency_hours": [18.0, 24.0, 36.0, 48.0],
        "median_pr_cycle_time_hours": [72.0, 96.0, 120.0, 144.0],
    }
    predictions = {
        "weekly_throughput": result["metrics"]["weekly_pr_throughput_mean"]["baseline"]["median"],
        "median_first_review_latency_hours": result["metrics"]["median_first_review_latency_hours"][
            "baseline"
        ]["median"],
        "median_pr_cycle_time_hours": result["metrics"]["median_pr_cycle_time_hours"]["baseline"][
            "median"
        ],
    }
    metrics: dict[str, Any] = {}
    for key, actual in truth.items():
        predicted = [float(predictions[key])] * len(actual) if predictions[key] is not None else []
        metrics[key] = {
            "errors": error_metrics(actual, predicted) if predicted else None,
            "actual": actual,
            "predicted_median": predictions[key],
            "evaluation_sample_n": len(actual),
        }
    return {
        "status": "available",
        "fixture_id": FIXTURE_ID,
        "holdout": {
            "evaluation_unit": "synthetic_registered_fixture",
            "sample_n": 4,
            "metric_results": metrics,
            "future_data_excluded": True,
            "zero_actuals_excluded_from_mape": True,
        },
        "conditional_interval": "simulation percentiles; not predictive coverage",
        "limitations": LIMITATIONS,
    }
