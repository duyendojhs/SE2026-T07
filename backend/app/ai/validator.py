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


def _starts_with_citation(line: str, index: int) -> bool:
    """Return True if ``line[index:]`` begins with ``[F<digits>]``."""
    return CITATION_RE.match(line, index) is not None


def _split_claims(text: str) -> list[str]:
    """Split output into claim units in linear O(n) time with trailing citations kept."""
    claims: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        length = len(line)
        start = 0
        index = 0
        while index < length:
            ch = line[index]
            boundary_end = -1
            if ch == "]":
                boundary_end = index + 1
                if boundary_end < length and line[boundary_end] == ".":
                    boundary_end += 1
            elif ch in ".!?":
                boundary_end = index + 1
            if boundary_end != -1 and boundary_end < length and line[boundary_end].isspace():
                next_idx = boundary_end
                while next_idx < length and line[next_idx].isspace():
                    next_idx += 1
                if next_idx < length and not _starts_with_citation(line, next_idx):
                    segment = line[start:boundary_end].strip()
                    if segment:
                        claims.append(segment)
                    start = next_idx
                    index = next_idx
                    continue
                index = next_idx
                continue
            index += 1
        tail = line[start:].strip()
        if tail:
            claims.append(tail)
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

    uncited_claim_error = False
    multi_citation_numeric_error = False
    unsourced_number: str | None = None
    for claim in _split_claims(text):
        claim_cited = [f"F{match}" for match in CITATION_RE.findall(claim)]
        distinct_cited = set(claim_cited)
        without_citations = CITATION_RE.sub("", claim)
        stripped = without_citations.strip()
        if not any(ch.isalnum() for ch in stripped):
            continue
        tokens = NUMBER_RE.findall(without_citations)
        token_values: set[float] = set()
        for token in tokens:
            try:
                token_values.add(round(float(token), 2))
            except ValueError:
                continue
        if facts and not refusal and not claim_cited:
            # Allow a standalone trusted heading ending with ":" (e.g. "2026-W50:")
            # whose numbers all come from allowed_numbers; every prose claim must cite a fact.
            is_heading = (
                stripped.endswith(":")
                and not any(punct in stripped for punct in ".!?")
                and token_values.issubset(extra_allowed)
            )
            if not is_heading:
                uncited_claim_error = True
                continue
        if not tokens:
            continue
        if facts and not refusal and len(distinct_cited) > 1:
            multi_citation_numeric_error = True
            continue
        if claim_cited:
            claim_allowed = set(extra_allowed)
            for fact_id in distinct_cited:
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

    if uncited_claim_error and "missing citation" not in errors:
        errors.append("missing citation")
    if multi_citation_numeric_error:
        errors.append("multiple citations in numeric claim")
    if unsourced_number is not None:
        errors.append(f"unsourced number: {unsourced_number}")
    return ValidationResult(ok=not errors, errors=tuple(errors), cited_fact_ids=cited)
