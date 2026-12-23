"""Method C simulator mechanics and aggregate service boundary."""

from .censoring import MultiStateModel, fit_multistate
from .core import SimulationResult, simulate, validate_records
from .models import ObservationWindow, PRRecord
from .service import run_backtest, run_synthetic_scenario

__all__ = [
    "MultiStateModel",
    "ObservationWindow",
    "PRRecord",
    "SimulationResult",
    "fit_multistate",
    "simulate",
    "validate_records",
    "run_backtest",
    "run_synthetic_scenario",
]
