"""Markdown progress export renderer (FR-20, issue #71).

Renders aggregates and team/module findings only. The renderer takes
already-computed metric results and allowlisted finding payloads, so
the export numbers match the on-screen payloads for the same `as_of`
by construction. No login, email, or raw identifier is rendered.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from app.metrics.service import MetricResult

MAX_TITLE_CHARS = 200


def _format_value(value: float | None) -> str:
    if value is None:
        return "not enough data"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _clean_title(title: Any) -> str:
    text = " ".join(str(title).split())
    return text[:MAX_TITLE_CHARS]


def render_progress_markdown(
    tenant_slug: str,
    as_of: datetime,
    metrics: Sequence[MetricResult],
    findings: Sequence[Mapping[str, Any]],
) -> str:
    lines: list[str] = [
        f"# Progress report: {tenant_slug}",
        "",
        f"Generated at `{as_of.isoformat()}` from stored team metadata.",
        "",
        "## Metrics",
        "",
        "| Metric | Value | n | Signal |",
        "|---|---|---|---|",
    ]
    for metric in metrics:
        signal = "weak signal" if metric.weak_signal else "ok"
        lines.append(
            f"| {metric.key} | {_format_value(metric.value)} {metric.unit} "
            f"| {metric.n} | {signal} |"
        )
    lines.extend(["", "## Findings", ""])
    if not findings:
        lines.append("No findings at this `as_of`.")
    else:
        lines.extend(
            [
                "| Rule | Severity | Status | Priority | Detected | Title |",
                "|---|---|---|---|---|---|",
            ]
        )
        for finding in findings:
            lines.append(
                "| {rule_id} | {severity} | {status} | {priority} | {detected} | {title} |".format(
                    rule_id=finding.get("rule_id", ""),
                    severity=finding.get("severity", ""),
                    status=finding.get("status", ""),
                    priority=_format_value(finding.get("priority_score")),
                    detected=finding.get("detected_at", ""),
                    title=_clean_title(finding.get("title", "")),
                )
            )
    lines.append("")
    return "\n".join(lines)
