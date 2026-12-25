"""Cited facts builder for weekly summaries (FR-10, ADR-005, issue #55).

Facts are numbered (F1, F2, ...) and built only from metrics and findings
payloads. Each fact is a plain sentence a person can read, with the names the
interface uses (#322), and `numbers` holds every number that sentence shows.

Finding titles are untrusted text and are never shown. They reach the prompt
only (`prompt_text`): angle brackets stripped, capped at 200 chars, wrapped in
``<untrusted>...</untrusted>`` markers and with digits stripped so the
validator invariant (every number in output traceable to a fact) can hold.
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

# The same names as the interface (frontend/src/shared/lib/labels.ts).
RULE_NAMES = {
    "module_coverage_risk": "Module with one author and no reviews",
    "review_concentration": "Reviews concentrated on few people",
    "review_latency": "Slow first reviews",
    "review_too_fast": "Large pull request approved quickly",
    "stale_issue": "Stale issues",
    "stale_pr": "Stale pull requests",
    "wip_limit": "Too many open pull requests",
}
_SEVERITIES = {"critical", "high", "warning", "medium", "low", "info"}
_STATUSES = {"open": "Open", "acknowledged": "Acknowledged", "resolved": "Resolved"}


@dataclass(frozen=True)
class _Metric:
    """How one metric reads. `{v}` is the value and `{are}` agrees with it."""

    sentence: str
    name: str
    one: str
    many: str
    decimals: int = 0
    noun: tuple[str, str] = ("", "")
    shows_sample: bool = True


_PRS_ON_RECORD = ("pull request on record", "pull requests on record")
_ISSUES_ON_RECORD = ("issue on record", "issues on record")
_METRICS = {
    "cycle_time_hours": _Metric(
        "The median pull request cycle time is {v} {noun}",
        "median pull request cycle time",
        "merged pull request",
        "merged pull requests",
        decimals=1,
        noun=("hour", "hours"),
    ),
    "review_latency_hours": _Metric(
        "The median time to first review is {v} {noun}",
        "median time to first review",
        "reviewed pull request",
        "reviewed pull requests",
        decimals=1,
        noun=("hour", "hours"),
    ),
    "wip_count": _Metric(
        "There {are} {v} open {noun}, without drafts",
        "count of open pull requests",
        *_PRS_ON_RECORD,
        noun=("pull request", "pull requests"),
    ),
    "throughput_per_week": _Metric(
        "{v} {noun} merged in the last week",
        "count of merged pull requests",
        "merged pull request",
        "merged pull requests",
        noun=("pull request was", "pull requests were"),
        shows_sample=False,
    ),
    "stale_pr_count": _Metric(
        "There {are} {v} stale {noun}",
        "count of stale pull requests",
        *_PRS_ON_RECORD,
        noun=("pull request", "pull requests"),
    ),
    "stale_issue_count": _Metric(
        "There {are} {v} stale {noun}",
        "count of stale issues",
        *_ISSUES_ON_RECORD,
        noun=("issue", "issues"),
    ),
    "review_concentration_hhi": _Metric(
        "Review concentration is {v}",
        "review concentration",
        "review by a person",
        "reviews by people",
        decimals=2,
    ),
    "prs_awaiting_review": _Metric(
        "There {are} {v} {noun} awaiting review",
        "count of pull requests awaiting review",
        *_PRS_ON_RECORD,
        noun=("pull request", "pull requests"),
    ),
}
_OTHER_METRIC = _Metric("Another measure is {v}", "other measure", "record", "records", decimals=2)


@dataclass(frozen=True)
class CitedFact:
    fact_id: str
    text: str
    source: str
    value: float | None = None
    numbers: tuple[float, ...] = ()
    # What the model reads when it differs from the sentence a person reads.
    prompt_text: str | None = None


def _format_number(value: float, decimals: int) -> str:
    # A small value keeps two decimals, so that it does not read as zero.
    text = f"{value:.{max(decimals, 2) if abs(value) < 1 else decimals}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def metric_fact(metric: MetricResult) -> tuple[str, tuple[float, ...]]:
    """One sentence without its full stop, and the numbers it shows."""
    words = _METRICS.get(metric.key, _OTHER_METRIC)
    sample = f"{metric.n} {words.one if metric.n == 1 else words.many}"
    if metric.value is None:
        return f"There is no {words.name} yet ({sample})", (float(metric.n),)
    shown = _format_number(metric.value, words.decimals)
    single = float(shown) == 1
    text = words.sentence.format(
        v=shown, are="is" if single else "are", noun=words.noun[0 if single else 1]
    )
    numbers: tuple[float, ...] = (float(shown),)
    if words.shows_sample:
        text += f", based on {sample}"
        numbers += (float(metric.n),)
    if metric.weak_signal:
        text += " (a small sample)"
    return text, numbers


def finding_sentence(rule_id: str, severity: str, status: str) -> str:
    """A finding in words, without its full stop. No title and no identifier."""
    state = _STATUSES.get(status)
    head = f"{state} finding" if state else "Finding with unknown status"
    level = severity if severity in _SEVERITIES else "unknown"
    return f"{head}, {level} severity: {RULE_NAMES.get(rule_id, 'Other finding type')}"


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

    def add(
        text: str,
        source: str,
        value: float | None = None,
        numbers: tuple[float, ...] = (),
        prompt_text: str | None = None,
    ) -> None:
        if len(facts) >= max_facts:
            return
        facts.append(
            CitedFact(
                fact_id=f"F{len(facts) + 1}",
                text=text,
                source=source,
                value=value,
                numbers=numbers,
                prompt_text=prompt_text,
            )
        )

    for metric in metrics:
        text, numbers = metric_fact(metric)
        value = None if metric.value is None else float(metric.value)
        add(f"{text}.", f"metric:{metric.key}", value, numbers)
    for finding in findings:
        rule_id = str(finding.get("rule_id", "unknown"))
        severity = str(finding.get("severity", "unknown"))
        status = str(finding.get("status", "unknown"))
        title = _sanitize_title(finding.get("title", ""))
        text = f"{finding_sentence(rule_id, severity, status)}."
        add(text, f"finding:{rule_id}", prompt_text=f"{text} Title: {title}")
    return facts
