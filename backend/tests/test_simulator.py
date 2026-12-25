"""Offline DES simulator, backtest harness, privacy, and API tests (FR-17, ADR-007, #72)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.auth.session import SessionData, create_session_token
from app.models import Installation, PullRequest, Repository, Review, Tenant
from app.simulator import (
    SimPrFact,
    SimReviewFact,
    compute_mape_and_mae,
    replay_cohort,
    run_backtest,
    run_review_24h_simulation,
    validate_simulator_inputs,
)

START = datetime(2026, 10, 1, 0, 0, tzinfo=UTC)
END = START + timedelta(weeks=4)


def test_fixed_arrivals_and_constant_delays_reproduce_hand_calculated_metrics() -> None:
    # 4 PRs, one per week, each reviewed after 48h and merged 12h after review (60h cycle).
    prs = [
        SimPrFact(
            pr_id=f"pr-{i}",
            created_at=START + timedelta(days=i * 7),
            merged_at=START + timedelta(days=i * 7, hours=60),
        )
        for i in range(4)
    ]
    reviews = [
        SimReviewFact(pr_id=f"pr-{i}", submitted_at=START + timedelta(days=i * 7, hours=48))
        for i in range(4)
    ]

    baseline, excluded = replay_cohort(prs, reviews, window_start=START, window_end=END)
    assert all(v == 0 for v in excluded.values())
    assert baseline.n_prs == 4
    assert baseline.n_reviewed == 4
    assert baseline.n_merged == 4
    assert baseline.n_censored_cycle == 0
    assert baseline.throughput_per_week == 1.0
    assert baseline.median_review_latency_hours == 48.0
    assert baseline.median_cycle_time_hours == 60.0
    assert baseline.wip_at_window_end == 0
    assert baseline.reviewed_within_24h_rate == 0.0

    # Under 24h cap: review latency drops 48h -> 24h, merge remains separate (+12h -> 36h cycle).
    policy, _ = replay_cohort(
        prs, reviews, window_start=START, window_end=END, policy_cap_hours=24.0
    )
    assert policy.median_review_latency_hours == 24.0
    assert policy.median_cycle_time_hours == 36.0
    assert policy.reviewed_within_24h_rate == 1.0


def test_baseline_already_within_24h_produces_zero_policy_delta() -> None:
    prs = [
        SimPrFact(
            pr_id=f"pr-{i}",
            created_at=START + timedelta(days=i * 5),
            merged_at=START + timedelta(days=i * 5, hours=18),
        )
        for i in range(4)
    ]
    reviews = [
        SimReviewFact(pr_id=f"pr-{i}", submitted_at=START + timedelta(days=i * 5, hours=10))
        for i in range(4)
    ]
    result = run_review_24h_simulation(
        prs, reviews, window_start=START, window_end=END, seed=7, runs=50
    )
    assert result.observed_replay == result.policy_replay
    assert result.paired_delta_intervals["median_review_latency_hours"].median == 0.0
    assert result.paired_delta_intervals["median_cycle_time_hours"].median == 0.0


def test_zero_arrivals_and_zero_denominator_mape_never_divide_by_zero() -> None:
    result = run_review_24h_simulation([], [], window_start=START, window_end=END, seed=1, runs=20)
    assert result.observed_replay.n_prs == 0
    assert result.observed_replay.throughput_per_week == 0.0
    assert result.observed_replay.median_review_latency_hours is None
    assert result.observed_replay.median_cycle_time_hours is None

    valid_n, excluded_zero, mape, mae = compute_mape_and_mae([0.0, 0.0], [1.0, 2.0])
    assert valid_n == 0
    assert excluded_zero == 2
    assert mape is None
    assert mae == 1.5


def test_censoring_drafts_boundary_and_simultaneous_event_precedence() -> None:
    same_instant = START + timedelta(days=2)
    prs = [
        # Simultaneous arrival, review, and merge -> precedence keeps review before merge.
        SimPrFact(pr_id="instant", created_at=same_instant, merged_at=same_instant),
        # Unmerged open PR with no review -> censored for both cycle time and review latency.
        SimPrFact(pr_id="open-unreviewed", created_at=START + timedelta(days=5)),
        # Closed without merge -> censored cycle time (never 0), not WIP.
        SimPrFact(
            pr_id="closed-unmerged",
            created_at=START + timedelta(days=6),
            closed_at=START + timedelta(days=8),
        ),
        # Draft PR -> excluded and counted.
        SimPrFact(pr_id="draft", created_at=START + timedelta(days=3), is_draft=True),
        # Event exactly at window_end -> outside half-open [start, end).
        SimPrFact(pr_id="at-end", created_at=END),
    ]
    reviews = [
        SimReviewFact(pr_id="instant", submitted_at=same_instant),
        # Bot and self-reply reviews are non-qualifying.
        SimReviewFact(pr_id="open-unreviewed", submitted_at=START + timedelta(days=6), is_bot=True),
        SimReviewFact(
            pr_id="open-unreviewed", submitted_at=START + timedelta(days=6), is_self_reply=True
        ),
    ]

    metrics, excluded = replay_cohort(prs, reviews, window_start=START, window_end=END)
    assert excluded["draft"] == 1
    assert excluded["outside_window"] == 1
    assert excluded["non_qualifying_review"] == 2
    assert metrics.n_prs == 3
    assert metrics.n_reviewed == 1
    assert metrics.n_merged == 1
    assert metrics.n_censored_cycle == 2
    assert metrics.n_censored_review == 2
    assert metrics.median_review_latency_hours == 0.0
    assert metrics.median_cycle_time_hours == 0.0
    assert metrics.wip_at_window_end == 1


def test_fixed_seed_determinism_and_chronological_backtest() -> None:
    # 6-week stationary synthetic history: 2 PRs/week, 30h review latency, 42h cycle time.
    fit_start = START
    fit_end = START + timedelta(weeks=4)
    eval_start = fit_end
    eval_end = eval_start + timedelta(weeks=2)

    prs: list[SimPrFact] = []
    reviews: list[SimReviewFact] = []
    for idx in range(12):
        created = fit_start + timedelta(hours=idx * 84)
        prs.append(
            SimPrFact(
                pr_id=f"syn-{idx}",
                created_at=created,
                merged_at=created + timedelta(hours=42),
            )
        )
        reviews.append(
            SimReviewFact(pr_id=f"syn-{idx}", submitted_at=created + timedelta(hours=30))
        )

    sim1 = run_review_24h_simulation(
        prs, reviews, window_start=fit_start, window_end=eval_end, seed=123, runs=100
    )
    sim2 = run_review_24h_simulation(
        prs, reviews, window_start=fit_start, window_end=eval_end, seed=123, runs=100
    )
    assert sim1.to_dict() == sim2.to_dict()

    bt = run_backtest(
        prs,
        reviews,
        fit_start=fit_start,
        fit_end=fit_end,
        eval_start=eval_start,
        eval_end=eval_end,
        seed=123,
        runs=150,
        calibration_mode="synthetic",
    )
    assert bt.metrics["median_review_latency_hours"].mape_percent == 0.0
    assert bt.metrics["median_cycle_time_hours"].mape_percent == 0.0
    assert bt.metrics["throughput_per_week"].mape_percent is not None
    assert bt.metrics["throughput_per_week"].mape_percent <= 35.0
    assert bt.caveats

    # Overlapping eval window must be rejected (no data leakage).
    with pytest.raises(ValueError, match="chronological"):
        run_backtest(
            prs,
            reviews,
            fit_start=fit_start,
            fit_end=fit_end,
            eval_start=fit_start + timedelta(weeks=2),
            eval_end=eval_end,
        )


def test_privacy_input_validator_rejects_forbidden_keys_and_naive_timestamps() -> None:
    for banned in ("body", "patch", "diff", "diff_hunk", "comment_body"):
        with pytest.raises(ValueError, match="forbidden"):
            validate_simulator_inputs(
                [{"pr_id": "1", "created_at": START, banned: "secret code"}],
                [],
            )

    with pytest.raises(ValueError, match="naive timestamp"):
        validate_simulator_inputs(
            [{"pr_id": "1", "created_at": datetime(2026, 10, 1, 0, 0)}],
            [],
        )


def test_simulator_api_enforces_tenant_isolation_and_emits_no_member_identities(
    client: TestClient, session: Session
) -> None:
    now = datetime.now(UTC)

    def _seed(slug: str, gh_id: int, author: str, reviewer: str, latency_h: int) -> None:
        tenant = Tenant(slug=slug, name=slug)
        session.add(tenant)
        session.commit()
        inst = Installation(tenant_id=tenant.id, installation_id=gh_id, account_login=slug)
        session.add(inst)
        session.commit()
        repo = Repository(
            tenant_id=tenant.id,
            installation_id=inst.id,
            github_id=gh_id + 1,
            full_name=f"{slug}/repo",
        )
        session.add(repo)
        session.commit()
        pr = PullRequest(
            tenant_id=tenant.id,
            repo_id=repo.id,
            github_id=gh_id + 10,
            number=1,
            title="PR 1",
            state="closed",
            author_login=author,
            created_at=now - timedelta(days=10),
            updated_at=now - timedelta(days=5),
            merged_at=now - timedelta(days=10) + timedelta(hours=latency_h + 6),
        )
        session.add(pr)
        session.commit()
        session.refresh(pr)
        session.add(
            Review(
                tenant_id=tenant.id,
                pr_id=pr.id,
                github_id=gh_id + 20,
                reviewer_login=reviewer,
                state="APPROVED",
                submitted_at=now - timedelta(days=10) + timedelta(hours=latency_h),
            )
        )
        session.commit()

    _seed("sim-tenant-a", 7100, "alice-secret-login", "bob-secret-login", 48)
    _seed("sim-tenant-b", 7200, "carol-secret-login", "dave-secret-login", 6)

    # Unauthenticated -> 401.
    assert client.get("/api/v1/tenants/sim-tenant-a/simulator/review-24h").status_code == 401

    token_a = create_session_token(
        SessionData(
            github_id=7101, login="alice-secret-login", tenant_slug="sim-tenant-a", role="owner"
        )
    )
    client.cookies.set("gpc_session", token_a)

    # Cross-tenant -> 403.
    assert client.get("/api/v1/tenants/sim-tenant-b/simulator/review-24h").status_code == 403

    resp = client.get(
        "/api/v1/tenants/sim-tenant-a/simulator/review-24h",
        params={"weeks": 8, "seed": 42, "runs": 30},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["observed_replay"]["n_prs"] == 1
    assert body["observed_replay"]["median_review_latency_hours"] == 48.0
    assert body["policy_replay"]["median_review_latency_hours"] == 24.0
    assert body["policy_replay"]["median_cycle_time_hours"] == 30.0

    # Zero member logins or individual scores in serialized output (ADR-007, ADR-009).
    serialized = repr(body).lower()
    for secret in ("alice-secret-login", "bob-secret-login", "carol-secret-login", "score", "rank"):
        assert secret not in serialized
