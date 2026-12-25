"""Team-level discrete-event simulator and backtest harness (FR-17, ADR-007, #72).

Pure stdlib (`heapq`, `random`, `statistics`) implementation over already-ingested
PR and peer-review metadata. Zero GitHub calls, zero DB coupling, zero code/body
fields, and zero individual scores or member identities in output.
"""

from app.simulator.backtest import compute_mape_and_mae, run_backtest
from app.simulator.engine import replay_cohort, run_review_24h_simulation
from app.simulator.models import (
    DEFAULT_CAVEATS,
    SIMULATOR_VERSION,
    BacktestMetricError,
    BacktestResult,
    IntervalEstimate,
    ScenarioMetrics,
    SimPrFact,
    SimReviewFact,
    SimulationResult,
    validate_simulator_inputs,
)

__all__ = [
    "DEFAULT_CAVEATS",
    "SIMULATOR_VERSION",
    "BacktestMetricError",
    "BacktestResult",
    "IntervalEstimate",
    "ScenarioMetrics",
    "SimPrFact",
    "SimReviewFact",
    "SimulationResult",
    "compute_mape_and_mae",
    "replay_cohort",
    "run_backtest",
    "run_review_24h_simulation",
    "validate_simulator_inputs",
]
