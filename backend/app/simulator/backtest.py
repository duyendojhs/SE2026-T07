"""Chronological holdout and synthetic backtest harness for FR-17 (ADR-007, D-16)."""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import datetime

from app.simulator.engine import (
    MAX_RUNS,
    _calibrate_empirical_samples,
    _interval,
    _require_aware_utc,
    _run_event_queue,
    _sample_cohort,
    prepare_cohort,
)
from app.simulator.models import (
    DEFAULT_CAVEATS,
    SIMULATOR_VERSION,
    BacktestMetricError,
    BacktestResult,
    SimPrFact,
    SimReviewFact,
)


def compute_mape_and_mae(
    observed: Sequence[float | None],
    forecast: Sequence[float | None],
) -> tuple[int, int, float | None, float | None]:
    """Compute zero-safe MAPE (%) and MAE over paired observations.

    Zero observed denominators are excluded from MAPE (never divided by zero or
    replaced with an epsilon) and reported in `excluded_zero_n`. Returns
    `mape=None` when `valid_n == 0`.
    """
    if len(observed) != len(forecast):
        raise ValueError("observed and forecast sequences must have equal length")
    pct_errors: list[float] = []
    abs_errors: list[float] = []
    excluded_zero = 0
    for obs, pred in zip(observed, forecast, strict=True):
        if obs is None or pred is None:
            continue
        abs_errors.append(abs(pred - obs))
        if obs == 0.0:
            excluded_zero += 1
            continue
        pct_errors.append(abs(pred - obs) / abs(obs) * 100.0)
    valid_n = len(pct_errors)
    mape = round(sum(pct_errors) / valid_n, 4) if valid_n > 0 else None
    mae = round(sum(abs_errors) / len(abs_errors), 4) if abs_errors else None
    return valid_n, excluded_zero, mape, mae


def run_backtest(
    prs: Sequence[SimPrFact],
    reviews: Sequence[SimReviewFact],
    *,
    fit_start: datetime,
    fit_end: datetime,
    eval_start: datetime,
    eval_end: datetime,
    seed: int = 42,
    runs: int = 1000,
    calibration_mode: str = "synthetic",
) -> BacktestResult:
    """Fit empirical DES strictly on `[fit_start, fit_end)` and evaluate on `[eval_start, eval_end)`.

    Enforces chronological ordering (`fit_start < fit_end <= eval_start < eval_end`)
    so future observations never leak into calibration (ADR-007, D-16).
    """
    f_start = _require_aware_utc(fit_start, "fit_start")
    f_end = _require_aware_utc(fit_end, "fit_end")
    e_start = _require_aware_utc(eval_start, "eval_start")
    e_end = _require_aware_utc(eval_end, "eval_end")
    if f_end <= f_start or e_end <= e_start or e_start < f_end:
        raise ValueError(
            "chronological split required: fit_start < fit_end <= eval_start < eval_end"
        )
    if runs < 1 or runs > MAX_RUNS:
        raise ValueError(f"runs must be between 1 and {MAX_RUNS}")

    fit_cohort, fit_excluded = prepare_cohort(prs, reviews, window_start=f_start, window_end=f_end)
    eval_cohort, eval_excluded = prepare_cohort(
        prs, reviews, window_start=e_start, window_end=e_end
    )
    observed = _run_event_queue(eval_cohort, window_start=e_start, window_end=e_end)

    gaps, lifecycles = _calibrate_empirical_samples(
        fit_cohort, window_start=f_start, window_end=f_end
    )
    rng = random.Random(seed)

    spec: tuple[tuple[str, str], ...] = (
        ("throughput_per_week", "prs/week"),
        ("median_review_latency_hours", "hours"),
        ("median_cycle_time_hours", "hours"),
    )
    sim_samples: dict[str, list[float]] = {name: [] for name, _ in spec}
    if gaps and lifecycles:
        for _ in range(runs):
            sim_cohort = _sample_cohort(
                rng, gaps, lifecycles, window_start=e_start, window_end=e_end
            )
            sim_m = _run_event_queue(sim_cohort, window_start=e_start, window_end=e_end)
            for name, _ in spec:
                val = getattr(sim_m, name)
                if val is not None:
                    sim_samples[name].append(float(val))

    metrics: dict[str, BacktestMetricError] = {}
    for name, unit in spec:
        interval = _interval(sim_samples[name])
        obs_val = getattr(observed, name)
        obs_float = float(obs_val) if obs_val is not None else None
        valid_n, excluded_zero, mape, mae = compute_mape_and_mae([obs_float], [interval.median])
        metrics[name] = BacktestMetricError(
            metric=name,
            unit=unit,
            valid_n=valid_n,
            excluded_zero_n=excluded_zero,
            mape_percent=mape,
            mae=mae,
            observed_mean=obs_float,
            forecast_interval=interval,
        )

    return BacktestResult(
        simulator_version=SIMULATOR_VERSION,
        calibration_mode=calibration_mode,
        fit_start=f_start,
        fit_end=f_end,
        eval_start=e_start,
        eval_end=e_end,
        seed=seed,
        runs=runs,
        metrics=metrics,
        fit_excluded_counts=fit_excluded,
        eval_excluded_counts=eval_excluded,
        caveats=DEFAULT_CAVEATS,
    )
