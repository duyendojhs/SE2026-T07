"""AI weekly summary (FR-10, ADR-005).

The LLM narrates cited facts only. It never computes numbers.
"""

from app.ai.eval import run_eval
from app.ai.facts import MAX_FACTS, MAX_TITLE_CHARS, CitedFact, build_facts
from app.ai.fallback import REFUSAL_TEXT, render_template_summary
from app.ai.mock import MockProvider, ProviderError, SummaryProvider
from app.ai.prompt import build_prompt
from app.ai.service import SummaryResult, generate_weekly_summary
from app.ai.validator import ValidationResult, validate_summary

__all__ = [
    "MAX_FACTS",
    "MAX_TITLE_CHARS",
    "REFUSAL_TEXT",
    "CitedFact",
    "MockProvider",
    "ProviderError",
    "SummaryProvider",
    "SummaryResult",
    "ValidationResult",
    "build_facts",
    "build_prompt",
    "generate_weekly_summary",
    "render_template_summary",
    "run_eval",
    "validate_summary",
]
