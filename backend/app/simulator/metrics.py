"""Backtest errors and empirical simulation intervals."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


def error_metrics(
    actual: Sequence[float], predicted: Sequence[float]
) -> dict[str, float | int | None]:
    if len(actual) != len(predicted):
        raise ValueError("actual and predicted lengths must match")
    if not actual:
        return {"n": 0, "mae": None, "mape_pct": None, "mape_n": 0, "zero_actual_n": 0}
    errors = [abs(a - p) for a, p in zip(actual, predicted, strict=True)]
    valid_pct = [100 * error / abs(a) for error, a in zip(errors, actual, strict=True) if a != 0]
    return {
        "n": len(actual),
        "mae": sum(errors) / len(errors),
        "mape_pct": sum(valid_pct) / len(valid_pct) if valid_pct else None,
        "mape_n": len(valid_pct),
        "zero_actual_n": sum(a == 0 for a in actual),
    }


def percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    if not 0 <= q <= 100:
        raise ValueError("q must be in [0, 100]")
    sorted_values = sorted(values)
    position = (len(sorted_values) - 1) * q / 100
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = position - lower
    return sorted_values[lower] * (1 - fraction) + sorted_values[upper] * fraction


def summarize_paired_metrics(
    baseline: Sequence[Mapping[str, float | int | None]],
    scenario: Sequence[Mapping[str, float | int | None]],
) -> dict[str, object]:
    if len(baseline) != len(scenario) or not baseline:
        raise ValueError("paired replication arrays must be non-empty and equal length")
    keys = sorted(
        set.intersection(*(set(row) for row in baseline), *(set(row) for row in scenario))
    )
    summary: dict[str, object] = {}
    for key in keys:
        b: list[float] = []
        s: list[float] = []
        paired: list[float] = []
        for baseline_row, scenario_row in zip(baseline, scenario, strict=True):
            baseline_value = baseline_row[key]
            scenario_value = scenario_row[key]
            if baseline_value is not None:
                b.append(float(baseline_value))
            if scenario_value is not None:
                s.append(float(scenario_value))
            if baseline_value is not None and scenario_value is not None:
                paired.append(float(scenario_value) - float(baseline_value))
        summary[key] = {
            "baseline_median": percentile(b, 50),
            "baseline_p025": percentile(b, 2.5),
            "baseline_p975": percentile(b, 97.5),
            "scenario_median": percentile(s, 50),
            "scenario_p025": percentile(s, 2.5),
            "scenario_p975": percentile(s, 97.5),
            "paired_delta_median": percentile(paired, 50),
            "paired_delta_p025": percentile(paired, 2.5),
            "paired_delta_p975": percentile(paired, 97.5),
            "baseline_n": len(b),
            "scenario_n": len(s),
            "paired_n": len(paired),
        }
    return summary
