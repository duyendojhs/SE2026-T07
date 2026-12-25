"""Milestone forecast tests (issue #60): determinism, weak signal, empty."""

from datetime import UTC, datetime, timedelta

from app.metrics import forecast_milestone

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
HISTORY = [4, 6, 5, 7, 6, 8, 5, 6]


def test_forecast_is_deterministic_for_fixed_seed() -> None:
    first = forecast_milestone(HISTORY, 20, AS_OF)
    second = forecast_milestone(HISTORY, 20, AS_OF)
    assert first.to_dict() == second.to_dict()
    assert first.status == "ok"
    assert first.runs == 1000
    assert first.p50_weeks is not None and first.p80_weeks is not None
    assert first.p50_weeks <= first.p80_weeks
    assert 1.0 <= first.p50_weeks <= 10.0


def test_weak_signal_below_six_weeks_has_no_interval() -> None:
    result = forecast_milestone([5, 6, 7], 20, AS_OF)
    assert result.status == "weak_signal"
    assert result.p50_weeks is None
    assert result.p80_weeks is None
    assert result.prob_finish_by_deadline is None


def test_empty_milestone_is_not_applicable_without_division_by_zero() -> None:
    result = forecast_milestone(HISTORY, None, AS_OF)
    assert result.status == "not_applicable"
    assert result.p50_weeks is None
    empty_history = forecast_milestone([], None, AS_OF)
    assert empty_history.status == "not_applicable"
    assert empty_history.median_weekly_closes is None


def test_zero_remaining_is_complete() -> None:
    result = forecast_milestone(HISTORY, 0, AS_OF)
    assert result.status == "complete"
    assert result.p50_weeks == 0.0
    assert result.prob_finish_by_deadline == 1.0


def test_probability_of_finishing_by_deadline() -> None:
    generous = forecast_milestone(HISTORY, 20, AS_OF, deadline=AS_OF + timedelta(weeks=52))
    impossible = forecast_milestone(HISTORY, 2000, AS_OF, deadline=AS_OF + timedelta(weeks=1))
    assert generous.prob_finish_by_deadline is not None
    assert generous.prob_finish_by_deadline > 0.9
    assert impossible.prob_finish_by_deadline == 0.0


def test_zero_throughput_history_never_finishes() -> None:
    result = forecast_milestone([0] * 8, 5, AS_OF)
    assert result.status == "ok"
    assert result.finished_fraction == 0.0
    assert result.p50_weeks is None
    assert result.p80_weeks is None


def test_low_finished_fraction_does_not_fabricate_p50_or_p80() -> None:
    # Sparse 1-issue closes against a huge remaining count: most runs never finish
    # within 520 weeks, so P50/P80 must be None whenever finished_fraction is below
    # the corresponding quantile threshold.
    result = forecast_milestone([0, 0, 0, 0, 0, 0, 0, 1], 75, AS_OF)
    assert result.status == "ok"
    assert result.finished_fraction is not None
    assert 0.0 < result.finished_fraction < 0.50
    assert result.p50_weeks is None
    assert result.p80_weeks is None


def test_finishing_on_exact_max_simulation_week_counts_as_finished() -> None:
    # Constant 1 close/week with 520 remaining finishes on exact week 520.
    result = forecast_milestone([1] * 8, 520, AS_OF)
    assert result.status == "ok"
    assert result.finished_fraction == 1.0
    assert result.p50_weeks == 520.0
    assert result.p80_weeks == 520.0
