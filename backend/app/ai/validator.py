"""Summary validator (ADR-005, issue #55).

Rejects output that: cites unknown facts, uses numbers absent from
facts, omits citations, or uses person-targeting negative language.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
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
)

REFUSAL_PHRASE = "not enough data"


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: tuple[str, ...] = ()
    cited_fact_ids: tuple[str, ...] = field(default_factory=tuple)


def is_refusal(text: str) -> bool:
    return REFUSAL_PHRASE in text.lower()


def validate_summary(text: str, facts: Sequence[CitedFact]) -> ValidationResult:
    errors: list[str] = []
    if not text or not text.strip():
        return ValidationResult(ok=False, errors=("empty summary",))
    lowered = text.lower()
    for phrase in NEGATIVE_PERSON_PHRASES:
        if phrase in lowered:
            errors.append(f"negative person language: {phrase}")

    known_ids = {fact.fact_id for fact in facts}
    cited = tuple(f"F{match}" for match in CITATION_RE.findall(text))
    unknown = sorted(set(cited) - known_ids)
    if unknown:
        errors.append(f"unknown citations: {', '.join(unknown)}")
    if facts and not cited and not is_refusal(text):
        errors.append("missing citation")

    allowed_numbers: set[float] = set()
    for fact in facts:
        for number in fact.numbers:
            allowed_numbers.add(round(float(number), 2))
    without_citations = CITATION_RE.sub("", text)
    for token in NUMBER_RE.findall(without_citations):
        try:
            value = round(float(token), 2)
        except ValueError:
            continue
        if value not in allowed_numbers:
            errors.append(f"unsourced number: {token}")
            break
    return ValidationResult(ok=not errors, errors=tuple(errors), cited_fact_ids=cited)
