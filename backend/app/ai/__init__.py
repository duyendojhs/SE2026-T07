"""AI weekly summary (FR-10, ADR-005).

The LLM narrates cited facts only. It never computes numbers.
"""

from app.ai.facts import MAX_FACTS, MAX_TITLE_CHARS, CitedFact, build_facts
from app.ai.prompt import build_prompt
from app.ai.validator import ValidationResult, validate_summary

__all__ = [
    "MAX_FACTS",
    "MAX_TITLE_CHARS",
    "CitedFact",
    "ValidationResult",
    "build_facts",
    "build_prompt",
    "validate_summary",
]
