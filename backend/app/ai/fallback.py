"""Template fallback for weekly summaries (FR-10, issue #55)."""

from __future__ import annotations

from collections.abc import Sequence

from app.ai.facts import CitedFact

REFUSAL_TEXT = "Weekly summary refused: not enough data in facts."
QUESTION_REFUSAL_TEXT = "There is not enough data to answer this question."
TEMPLATE_MAX_ITEMS = 5


def refusal_summary() -> str:
    return REFUSAL_TEXT


def render_template_summary(facts: Sequence[CitedFact]) -> str:
    """Deterministic template built only from cited facts."""
    if not facts:
        return refusal_summary()
    items = [f"{fact.text} [{fact.fact_id}]" for fact in facts[:TEMPLATE_MAX_ITEMS]]
    return "Weekly summary: " + " ".join(items)
