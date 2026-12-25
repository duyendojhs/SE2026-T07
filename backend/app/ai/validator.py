"""Summary validator (ADR-005, issue #55).

Rejects output that: cites unknown facts, uses numbers absent from
facts, omits citations, or uses person-targeting negative language.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from app.ai.facts import CitedFact

CITATION_RE = re.compile(r"\[F(\d+)\]")
NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")

NEGATIVE_PERSON_PHRASES = (
    "silent member",
    "underperform",
    "lazy",
    "non-contributor",
    "non contributor",
    "blame",
    "dead weight",
    "freeloader",
    "worst performer",
    "lowest performer",
    "slacker",
)

REFUSAL_PHRASE = "not enough data"
# Prompt-only markup: untrusted text markers and the sign that replaces digits.
PROMPT_MARKERS = ("<untrusted", "</untrusted", "#")


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: tuple[str, ...] = ()
    cited_fact_ids: tuple[str, ...] = field(default_factory=tuple)


def is_refusal(text: str) -> bool:
    return REFUSAL_PHRASE in text.lower()


def extract_numbers(text: str) -> set[float]:
    """Return the numeric tokens the validator would see in ``text``."""
    values: set[float] = set()
    for token in NUMBER_RE.findall(text):
        try:
            values.add(round(float(token), 2))
        except ValueError:
            continue
    return values


def label_numbers(text: str) -> set[float]:
    """Numbers a model may echo from a trusted label (signed and unsigned)."""
    values = extract_numbers(text)
    return values | {abs(value) for value in values}


def validate_summary(
    text: str,
    facts: Sequence[CitedFact],
    *,
    allowed_numbers: Iterable[float] = (),
) -> ValidationResult:
    errors: list[str] = []
    if not text or not text.strip():
        return ValidationResult(ok=False, errors=("empty summary",))
    lowered = text.lower()
    for phrase in NEGATIVE_PERSON_PHRASES:
        if phrase in lowered:
            errors.append(f"negative person language: {phrase}")

    if any(marker in lowered for marker in PROMPT_MARKERS):
        errors.append("prompt markers in output")

    known_ids = {fact.fact_id for fact in facts}
    cited = tuple(f"F{match}" for match in CITATION_RE.findall(text))
    unknown = sorted(set(cited) - known_ids)
    if unknown:
        errors.append(f"unknown citations: {', '.join(unknown)}")
    if facts and not cited and not is_refusal(text):
        errors.append("missing citation")

    allowed: set[float] = set()
    for fact in facts:
        for number in fact.numbers:
            allowed.add(round(float(number), 2))
    for number in allowed_numbers:
        allowed.add(round(float(number), 2))
    without_citations = CITATION_RE.sub("", text)
    for token in NUMBER_RE.findall(without_citations):
        try:
            value = round(float(token), 2)
        except ValueError:
            continue
        if value not in allowed:
            errors.append(f"unsourced number: {token}")
            break
    return ValidationResult(ok=not errors, errors=tuple(errors), cited_fact_ids=cited)
