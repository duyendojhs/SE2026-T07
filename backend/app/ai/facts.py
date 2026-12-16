"""Cited facts builder for weekly summaries (FR-10, ADR-005, issue #55).

Facts are numbered (F1, F2, ...) and built only from metrics and
findings payloads. Finding titles are untrusted text: angle brackets
are stripped, the title is capped at 200 chars, wrapped in
``<untrusted>...</untrusted>`` markers and digits are stripped so the
validator invariant (every number in output traceable to a fact) can
hold.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.metrics.service import MetricResult

MAX_TITLE_CHARS = 200
MAX_FACTS = 40

_DIGITS = re.compile(r"\d")


@dataclass(frozen=True)
class CitedFact:
    fact_id: str
    text: str
    source: str
    value: float | None = None
    numbers: tuple[float, ...] = ()


def _format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _sanitize_title(title: Any) -> str:
    text = " ".join(str(title).split())
    text = text.replace("<", "").replace(">", "")[:MAX_TITLE_CHARS]
    text = _DIGITS.sub("#", text)
    return f"<untrusted>{text}</untrusted>"


def build_facts(
    metrics: Sequence[MetricResult],
    findings: Sequence[Mapping[str, Any]],
    max_facts: int = MAX_FACTS,
) -> list[CitedFact]:
    facts: list[CitedFact] = []

    def add(text: str, source: str, value: float | None, numbers: tuple[float, ...]) -> None:
        if len(facts) >= max_facts:
            return
        facts.append(
            CitedFact(
                fact_id=f"F{len(facts) + 1}",
                text=text,
                source=source,
                value=value,
                numbers=numbers,
            )
        )

    for metric in metrics:
        if metric.value is None:
            text = f"{metric.key} has not enough data (n={metric.n})."
            add(text, f"metric:{metric.key}", None, (float(metric.n),))
        else:
            weak = " (weak signal)" if metric.weak_signal else ""
            text = (
                f"{metric.key} is {_format_number(metric.value)} {metric.unit} "
                f"(n={metric.n}){weak}."
            )
            add(
                text,
                f"metric:{metric.key}",
                float(metric.value),
                (float(metric.value), float(metric.n)),
            )
    for finding in findings:
        rule_id = str(finding.get("rule_id", "unknown"))
        severity = str(finding.get("severity", "unknown"))
        status = str(finding.get("status", "unknown"))
        title = _sanitize_title(finding.get("title", ""))
        text = f"Finding {rule_id} ({severity}, {status}): {title}."
        add(text, f"finding:{rule_id}", None, ())
    return facts
