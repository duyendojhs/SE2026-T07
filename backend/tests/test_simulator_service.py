import random
from datetime import UTC, datetime, timedelta

import pytest

from app.simulator import ObservationWindow, PRRecord, fit_multistate, simulate
from app.simulator.metrics import error_metrics
from app.simulator.service import run_backtest, run_synthetic_scenario


def test_method_c_service_is_seed_reproducible_and_paired() -> None:
    first = run_synthetic_scenario(seed=77, replications=10, weeks=4)
    second = run_synthetic_scenario(seed=77, replications=10, weeks=4)
    assert first == second
    assert first["metrics"]["weekly_pr_throughput_mean"]["baseline"]["n"] == 10
    assert first["metrics"]["weekly_pr_throughput_mean"]["paired_delta"]["n"] == 10
    assert first["disclosures"]["predictive_coverage_research_gate_passed"] is False


def test_fit_truncates_post_cutoff_lifecycle_and_terminal_events() -> None:
    created = datetime(2025, 1, 1, tzinfo=UTC)
    cutoff = created + timedelta(days=7)
    row = PRRecord(
        "t",
        "r",
        1,
        created,
        first_review_at=cutoff + timedelta(hours=1),
        merged_at=cutoff + timedelta(days=1),
    )
    model = fit_multistate([row], cutoff=cutoff)
    assert model.unreviewed.n_censored == 1
    assert model.unreviewed.n_events == 0
    assert model.reviewed.n_events == 0


def test_tenant_and_repository_identity_are_enforced() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    window = ObservationWindow(start, start + timedelta(days=7))
    row = PRRecord("other", "repo", 1, start + timedelta(hours=1))
    with pytest.raises(ValueError, match="cross-tenant"):
        simulate([row], tenant_id="tenant", window=window)


def test_exact_24h_boundary_counts_as_met() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    row = PRRecord("t", "r", 1, start, first_review_at=start + timedelta(hours=24))
    result = simulate(
        [row], tenant_id="t", window=ObservationWindow(start, start + timedelta(hours=36))
    )
    assert result.metrics["reviewed_within_24h_pct"] == 100


def test_half_open_window_excludes_arrival_at_end() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError, match="window end"):
        simulate(
            [PRRecord("t", "r", 1, start + timedelta(days=7))],
            tenant_id="t",
            window=ObservationWindow(start, start + timedelta(days=7)),
        )


def test_weekly_boundary_merge_belongs_to_following_half_open_bucket() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    row = PRRecord("t", "r", 1, start, merged_at=start + timedelta(days=7))
    result = simulate(
        [row], tenant_id="t", window=ObservationWindow(start, start + timedelta(days=14))
    )
    assert [week["throughput"] for week in result.weekly] == [0, 1]
    assert [week["wip_at_end"] for week in result.weekly] == [1, 0]


def test_window_start_merge_is_counted_and_carry_in_is_retained() -> None:
    start = datetime(2025, 1, 8, tzinfo=UTC)
    carry = PRRecord(
        "t",
        "r",
        1,
        start - timedelta(days=2),
        first_review_at=start - timedelta(days=1),
        merged_at=start,
    )
    result = simulate(
        [carry], tenant_id="t", window=ObservationWindow(start, start + timedelta(days=7))
    )
    assert result.metrics["weekly_pr_throughput_mean"] == 1
    assert result.counts["merged"] == 1
    assert result.counts["reviewed"] == 0


def test_pre_window_terminal_cannot_enter_open_risk_set() -> None:
    start = datetime(2025, 1, 8, tzinfo=UTC)
    row = PRRecord("t", "r", 1, start - timedelta(days=2), merged_at=start - timedelta(hours=1))
    with pytest.raises(ValueError, match="not at risk"):
        simulate([row], tenant_id="t", window=ObservationWindow(start, start + timedelta(days=7)))


def test_same_time_review_precedes_competing_merge_terminal() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    event_time = start + timedelta(hours=5)
    row = PRRecord("t", "r", 1, start, first_review_at=event_time, merged_at=event_time)
    result = simulate(
        [row], tenant_id="t", window=ObservationWindow(start, start + timedelta(days=7))
    )
    assert result.counts["reviewed"] == 1
    assert result.counts["merged"] == 1


def test_empty_cohort_is_a_valid_empty_aggregate() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    result = simulate([], tenant_id="t", window=ObservationWindow(start, start + timedelta(days=7)))
    assert result.counts["arrivals"] == 0
    assert result.metrics["weekly_pr_throughput_mean"] == 0


def test_right_censoring_and_review_opportunity_counts_are_explicit() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    row = PRRecord("t", "r", 1, start + timedelta(days=1))
    result = simulate(
        [row], tenant_id="t", window=ObservationWindow(start, start + timedelta(hours=36))
    )
    assert result.counts["open_right_censored"] == 1
    assert result.counts["review_24h_censored_before_opportunity_n"] == 1


def test_carry_in_does_not_change_new_arrival_24h_denominator() -> None:
    start = datetime(2025, 1, 8, tzinfo=UTC)
    carry = PRRecord("t", "r", 1, start - timedelta(days=5))
    window = ObservationWindow(start, start + timedelta(days=7))
    baseline = simulate([carry], tenant_id="t", window=window)
    scenario = simulate([carry], tenant_id="t", window=window, cap_review_24h=True)
    assert baseline.counts["review_24h_complete_n"] == 0
    assert baseline.metrics["reviewed_within_24h_pct"] is None
    assert scenario.metrics["reviewed_within_24h_pct"] is None


def test_unsupported_transition_tail_retains_open_state() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    rows = [PRRecord("t", "r", 1, start, merged_at=start + timedelta(hours=2))]
    model = fit_multistate(rows, cutoff=start + timedelta(days=1))
    assert model.unreviewed.sample_residual(10**9, random.Random(1)) is None


def test_method_c_rejects_mixed_repository_calibration() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    rows = [PRRecord("t", repo, 1, start) for repo in ("r1", "r2")]
    with pytest.raises(ValueError, match="cross-repository"):
        fit_multistate(rows, cutoff=start + timedelta(days=1))


def test_duplicate_repo_pr_identity_rejected() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    window = ObservationWindow(start, start + timedelta(days=7))
    rows = [PRRecord("t", "r", 1, start + timedelta(hours=h)) for h in (1, 2)]
    with pytest.raises(ValueError, match="duplicate"):
        simulate(rows, tenant_id="t", window=window)


def test_mape_zero_denominators_are_reported() -> None:
    errors = error_metrics([0, 2], [5, 1])
    assert errors["zero_actual_n"] == 1
    assert errors["mape_n"] == 1
    assert errors["mae"] == 3


def test_backtest_reports_synthetic_holdout_and_caveats() -> None:
    result = run_backtest(seed=90, replications=10)
    assert result["holdout"]["future_data_excluded"] is True
    assert result["holdout"]["metric_results"]["weekly_throughput"]["errors"]["n"] == 4
    assert "not predictive coverage" in result["conditional_interval"]


def test_scenario_preserves_observed_post_review_merge_delay() -> None:
    result = run_synthetic_scenario(seed=123, replications=10, weeks=2)
    cycle = result["metrics"]["median_pr_cycle_time_hours"]
    assert cycle["scenario"]["median"] < cycle["baseline"]["median"]


def test_24h_policy_moves_merge_with_review_and_preserves_delay_across_week() -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    row = PRRecord(
        "t",
        "r",
        1,
        start,
        first_review_at=start + timedelta(days=6),
        merged_at=start + timedelta(days=8),
    )
    window = ObservationWindow(start, start + timedelta(days=14))

    baseline = simulate([row], tenant_id="t", window=window)
    scenario = simulate([row], tenant_id="t", window=window, cap_review_24h=True)

    assert [week["throughput"] for week in baseline.weekly] == [0, 1]
    assert [week["throughput"] for week in scenario.weekly] == [1, 0]
    assert [week["wip_at_end"] for week in baseline.weekly] == [1, 0]
    assert [week["wip_at_end"] for week in scenario.weekly] == [0, 0]
    assert baseline.metrics["median_first_review_latency_hours"] == 144
    assert scenario.metrics["median_first_review_latency_hours"] == 24
    assert baseline.metrics["median_pr_cycle_time_hours"] == 192
    assert scenario.metrics["median_pr_cycle_time_hours"] == 72
    assert 192 - 144 == 72 - 24


@pytest.mark.parametrize("seed,reps,weeks", [(-1, 10, 4), (0, 9, 4), (0, 10, 13)])
def test_bounded_parameters_reject_invalid_values(seed: int, reps: int, weeks: int) -> None:
    with pytest.raises(ValueError):
        run_synthetic_scenario(seed=seed, replications=reps, weeks=weeks)


def test_naive_timestamps_are_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        ObservationWindow(datetime(2025, 1, 1), datetime(2025, 1, 2))
