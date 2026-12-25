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
CLAIM_SPLIT_RE = re.compile(r"(?:(?<=\])\.?|(?<=[.!?]))\s+(?!\[F\d+\])")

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
    "burnout",
    "burned out",
    "unmotivated",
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


def _split_claims(text: str) -> list[str]:
    """Split output into claim units while keeping trailing citations attached."""
    claims: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        for part in CLAIM_SPLIT_RE.split(stripped):
            claim = part.strip()
            if claim:
                claims.append(claim)
    return claims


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

    facts_by_id = {fact.fact_id: fact for fact in facts}
    known_ids = set(facts_by_id)
    cited = tuple(f"F{match}" for match in CITATION_RE.findall(text))
    unknown = sorted(set(cited) - known_ids)
    if unknown:
        errors.append(f"unknown citations: {', '.join(unknown)}")
    refusal = is_refusal(text)
    if facts and not cited and not refusal:
        errors.append("missing citation")

    extra_allowed = {round(float(number), 2) for number in allowed_numbers}
    all_fact_numbers = {
        round(float(number), 2) for fact in facts for number in fact.numbers
    } | extra_allowed

    uncited_number_error = False
    unsourced_number: str | None = None
    for claim in _split_claims(text):
        claim_cited = [f"F{match}" for match in CITATION_RE.findall(claim)]
        without_citations = CITATION_RE.sub("", claim)
        tokens = NUMBER_RE.findall(without_citations)
        if not tokens:
            continue
        if facts and not refusal and not claim_cited:
            # Allow a pure trusted label heading (e.g. "2026-W50:") whose numbers
            # all come from allowed_numbers; require citations for factual numbers.
            token_values = set()
            for token in tokens:
                try:
                    token_values.add(round(float(token), 2))
                except ValueError:
                    continue
            if not token_values.issubset(extra_allowed):
                uncited_number_error = True
                continue
        if claim_cited:
            claim_allowed = set(extra_allowed)
            for fact_id in claim_cited:
                fact = facts_by_id.get(fact_id)
                if fact is not None:
                    claim_allowed.update(round(float(number), 2) for number in fact.numbers)
        else:
            claim_allowed = all_fact_numbers
        for token in tokens:
            try:
                value = round(float(token), 2)
            except ValueError:
                continue
            if value not in claim_allowed:
                unsourced_number = token
                break
        if unsourced_number is not None:
            break

    if uncited_number_error and "missing citation" not in errors:
        errors.append("missing citation")
    if unsourced_number is not None:
        errors.append(f"unsourced number: {unsourced_number}")
    return ValidationResult(ok=not errors, errors=tuple(errors), cited_fact_ids=cited)
