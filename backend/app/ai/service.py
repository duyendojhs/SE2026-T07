"""Weekly summary orchestration (FR-10, ADR-005, issue #55).

Flow: build cited facts -> prompt -> provider -> validator.
No facts: refusal, provider is never called.
Provider failure or invalid output: template fallback from the same
facts. The LLM never computes numbers; the validator enforces that.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.ai.facts import MAX_FACTS, build_facts
from app.ai.fallback import REFUSAL_TEXT, render_template_summary
from app.ai.mock import MockProvider, ProviderError, SummaryProvider
from app.ai.prompt import build_prompt
from app.ai.validator import label_numbers, validate_summary
from app.metrics.service import MetricResult

DEFAULT_TIMEOUT_SECONDS = 20.0
MAX_TIMEOUT_SECONDS = 60.0
DEFAULT_MAX_TOKENS = 800


@dataclass(frozen=True)
class SummaryResult:
    status: str
    text: str
    provider: str
    facts_used: int
    cited_fact_ids: tuple[str, ...] = ()
    validation_errors: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "text": self.text,
            "provider": self.provider,
            "facts_used": self.facts_used,
            "cited_fact_ids": list(self.cited_fact_ids),
            "validation_errors": list(self.validation_errors),
        }


def generate_weekly_summary(
    metrics: Sequence[MetricResult],
    findings: Sequence[Mapping[str, Any]],
    *,
    provider: SummaryProvider | None = None,
    week_label: str = "",
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    max_facts: int = MAX_FACTS,
) -> SummaryResult:
    if timeout_seconds <= 0 or timeout_seconds > MAX_TIMEOUT_SECONDS:
        raise ValueError(f"timeout_seconds must be in (0, {MAX_TIMEOUT_SECONDS}]")
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")

    facts = build_facts(metrics, findings, max_facts=max_facts)
    if not facts:
        return SummaryResult(
            status="refusal",
            text=REFUSAL_TEXT,
            provider=(provider.name if provider else MockProvider.name),
            facts_used=0,
            validation_errors=("no facts",),
        )

    active_provider: SummaryProvider = provider or MockProvider()
    prompt = build_prompt(facts, week_label)
    try:
        raw = active_provider.complete(
            prompt,
            facts,
            timeout_seconds=timeout_seconds,
            max_tokens=max_tokens,
        )
    except (ProviderError, TimeoutError):
        return SummaryResult(
            status="template",
            text=render_template_summary(facts),
            provider=active_provider.name,
            facts_used=len(facts),
            validation_errors=("provider_failure",),
        )

    # The week label is trusted, server-provided context echoed in the
    # prompt (for example a tenant slug or "2026-W50"). Numbers that come
    # from it are not invented by the model, so allow them through.
    validation = validate_summary(raw, facts, allowed_numbers=label_numbers(week_label))
    if not validation.ok:
        return SummaryResult(
            status="template",
            text=render_template_summary(facts),
            provider=active_provider.name,
            facts_used=len(facts),
            validation_errors=validation.errors,
        )
    # The built-in mock only repeats the facts, so it is not presented as AI.
    return SummaryResult(
        status="template" if active_provider.name == MockProvider.name else "llm",
        text=raw,
        provider=active_provider.name,
        facts_used=len(facts),
        cited_fact_ids=validation.cited_fact_ids,
    )
