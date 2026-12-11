"""20-case weekly summary eval harness (FR-10, issue #55).

Recorded targets are defaults pending team confirmation (acceptance
requires confirmation before S3). Cases are deterministic: 18 grounded
cases plus 2 refusal cases with empty fact inputs. The mock provider
runs offline; no external calls.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from app.ai.facts import build_facts
from app.ai.mock import SummaryProvider
from app.ai.service import generate_weekly_summary
from app.ai.validator import validate_summary
from app.metrics.service import MetricResult

EVAL_AS_OF = datetime(2026, 12, 10, tzinfo=UTC)
FAITHFULNESS_TARGET = 1.0
CITATION_TARGET = 1.0
TOTAL_CASES = 20


@dataclass(frozen=True)
class EvalCaseResult:
    case_id: str
    status: str
    passed: bool
    numbers_sourced: bool
    citations_valid: bool


def _case_inputs(index: int) -> tuple[list[MetricResult], list[dict[str, Any]]]:
    if index >= 18:
        return [], []
    metrics = [
        MetricResult(
            key="cycle_time_hours",
            value=float(10 + index),
            as_of=EVAL_AS_OF,
            n=5 + index,
            unit="hours",
        ),
        MetricResult(
            key="throughput_per_week",
            value=float(index % 7),
            as_of=EVAL_AS_OF,
            n=5 + index,
            unit="prs/week",
        ),
    ]
    findings: list[dict[str, Any]] = []
    if index % 3 == 0:
        findings.append(
            {
                "rule_id": "stale_pr",
                "severity": "warning",
                "status": "open",
                "title": "Stale open pull requests",
            }
        )
    return metrics, findings


def run_eval(provider: SummaryProvider | None = None) -> dict[str, Any]:
    results: list[EvalCaseResult] = []
    for index in range(TOTAL_CASES):
        metrics, findings = _case_inputs(index)
        summary = generate_weekly_summary(
            metrics,
            findings,
            provider=provider,
            week_label=f"eval-{index + 1}",
        )
        if index >= 18:
            passed = summary.status == "refusal"
            results.append(
                EvalCaseResult(
                    case_id=f"case-{index + 1:02d}",
                    status=summary.status,
                    passed=passed,
                    numbers_sourced=True,
                    citations_valid=True,
                )
            )
            continue
        facts = build_facts(metrics, findings)
        validation = validate_summary(summary.text, facts)
        results.append(
            EvalCaseResult(
                case_id=f"case-{index + 1:02d}",
                status=summary.status,
                passed=validation.ok,
                numbers_sourced=validation.ok,
                citations_valid=validation.ok,
            )
        )
    grounded = results[:18]
    passed_count = sum(1 for result in results if result.passed)
    return {
        "total": TOTAL_CASES,
        "passed": passed_count,
        "faithfulness_rate": (
            sum(1 for result in grounded if result.numbers_sourced) / len(grounded)
        ),
        "citation_rate": (
            sum(1 for result in grounded if result.citations_valid) / len(grounded)
        ),
        "targets": {
            "faithfulness": FAITHFULNESS_TARGET,
            "citation": CITATION_TARGET,
            "status": "recorded defaults, pending team confirmation",
        },
        "cases": [asdict(result) for result in results],
    }
