"""Canonical working-agreement metric catalog (pure constants, no DB imports)."""

from __future__ import annotations

from typing import Any

SUPPORTED_AGREEMENT_METRICS: tuple[dict[str, Any], ...] = (
    {
        "metric_key": "target_cycle_hours",
        "label": "Target PR cycle time",
        "unit": "hours",
        "default_comparator": "<=",
        "default_target": 48.0,
        "enforced_by": "pulse:perception_gap",
    },
    {
        "metric_key": "review_latency_hours",
        "label": "Median review latency",
        "unit": "hours",
        "default_comparator": "<=",
        "default_target": 48.0,
        "enforced_by": "rule:review_latency",
    },
    {
        "metric_key": "wip_count",
        "label": "Open non-draft PR limit (WIP)",
        "unit": "PRs",
        "default_comparator": "<=",
        "default_target": 5.0,
        "enforced_by": "rule:wip_limit",
    },
    {
        "metric_key": "review_concentration_hhi",
        "label": "Review concentration (HHI)",
        "unit": "index (0-1)",
        "default_comparator": "<=",
        "default_target": 0.5,
        "enforced_by": "rule:review_concentration",
    },
)

ENFORCED_BY: dict[str, str] = {
    item["metric_key"]: item["enforced_by"] for item in SUPPORTED_AGREEMENT_METRICS
}
