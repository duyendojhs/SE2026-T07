"""Summary providers (FR-10, issue #55).

Provider protocol: `complete(prompt, facts, timeout_seconds,
max_tokens) -> str`. The mock provider is the default and is fully
deterministic and offline. Real providers must stay behind the same
protocol so the validator and fallback paths are unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from app.ai.facts import CitedFact

MOCK_MAX_SENTENCES = 5


class ProviderError(RuntimeError):
    """Raised when a provider call fails or times out."""


class SummaryProvider(Protocol):
    name: str

    def complete(
        self,
        prompt: str,
        facts: Sequence[CitedFact],
        *,
        timeout_seconds: float,
        max_tokens: int,
    ) -> str: ...


class MockProvider:
    """Deterministic extractive provider for offline runs and eval."""

    name = "mock"

    def complete(
        self,
        prompt: str,
        facts: Sequence[CitedFact],
        *,
        timeout_seconds: float,
        max_tokens: int,
    ) -> str:
        sentences = [
            f"{fact.text} [{fact.fact_id}]" for fact in facts[:MOCK_MAX_SENTENCES]
        ]
        return "Weekly summary: " + " ".join(sentences)
