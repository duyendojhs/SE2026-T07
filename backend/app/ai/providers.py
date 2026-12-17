"""Real LLM provider adapters for weekly summaries (FR-10, ADR-005, #147).

Two adapters over ``httpx``:

- ``OpenAIProvider``: OpenAI-compatible ``/chat/completions`` endpoint.
- ``GeminiProvider``: Google Gemini ``:generateContent`` endpoint.

The LLM is off by default (``LLM_ENABLED=false``) and the factory falls
back to ``MockProvider`` when disabled, when the provider name is
unknown, or when no API key is configured. Every transport, HTTP or
parsing failure raises ``ProviderError`` so ``ai/service.py`` uses the
deterministic template from the same facts.

``BudgetedProvider`` caps requests per UTC day through Redis. When the
budget cannot be checked the call is refused (``ProviderError``) so the
template path is used rather than spending without a cap.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

import httpx
import redis

from app.ai.facts import CitedFact
from app.ai.mock import MockProvider, ProviderError, SummaryProvider
from app.core.config import settings

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_GEMINI_MODEL = "gemini-2.0-flash"
BUDGET_KEY_PREFIX = "gpc:llm:budget:"
BUDGET_TTL_SECONDS = 86_400


class OpenAIProvider:
    """OpenAI-compatible chat completions adapter."""

    name = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_OPENAI_MODEL,
        base_url: str = DEFAULT_OPENAI_BASE_URL,
        reasoning_max_tokens: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.reasoning_max_tokens = reasoning_max_tokens
        self.transport = transport

    def complete(
        self,
        prompt: str,
        facts: Sequence[CitedFact],
        *,
        timeout_seconds: float,
        max_tokens: int,
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0,
        }
        if self.reasoning_max_tokens is not None:
            # OpenRouter-compatible providers accept this reasoning budget;
            # capping it keeps free reasoning models from spending the whole
            # max_tokens budget before emitting visible text.
            payload["reasoning"] = {"max_tokens": self.reasoning_max_tokens}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            with httpx.Client(
                timeout=timeout_seconds, transport=self.transport
            ) as client:
                response = client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise ProviderError(f"openai request failed: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise ProviderError(f"openai http {response.status_code}")
        try:
            data = response.json()
            content: Any = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("openai malformed response") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("openai empty response")
        return content.strip()


class GeminiProvider:
    """Google Gemini generateContent adapter."""

    name = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_GEMINI_MODEL,
        base_url: str = DEFAULT_GEMINI_BASE_URL,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.transport = transport

    def complete(
        self,
        prompt: str,
        facts: Sequence[CitedFact],
        *,
        timeout_seconds: float,
        max_tokens: int,
    ) -> str:
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": 0,
            },
        }
        headers = {"x-goog-api-key": self.api_key}
        url = f"{self.base_url}/models/{self.model}:generateContent"
        try:
            with httpx.Client(
                timeout=timeout_seconds, transport=self.transport
            ) as client:
                response = client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderError(f"gemini request failed: {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise ProviderError(f"gemini http {response.status_code}")
        try:
            data = response.json()
            parts: Any = data["candidates"][0]["content"]["parts"]
            content = "".join(
                str(part.get("text", "")) for part in parts if isinstance(part, dict)
            )
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("gemini malformed response") from exc
        if not content.strip():
            raise ProviderError("gemini empty response")
        return content.strip()


def _budget_redis_client() -> Any:
    return redis.Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )


class BudgetedProvider:
    """Per-UTC-day request cap around any provider, enforced via Redis."""

    def __init__(
        self,
        inner: SummaryProvider,
        daily_budget: int,
        *,
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.inner = inner
        self.name = inner.name
        self.daily_budget = daily_budget
        self._client_factory = client_factory or _budget_redis_client

    def complete(
        self,
        prompt: str,
        facts: Sequence[CitedFact],
        *,
        timeout_seconds: float,
        max_tokens: int,
    ) -> str:
        if self.daily_budget <= 0:
            raise ProviderError("llm daily budget exhausted")
        key = f"{BUDGET_KEY_PREFIX}{datetime.now(UTC).date().isoformat()}"
        try:
            client = self._client_factory()
            used = int(client.incr(key))
            if used == 1:
                client.expire(key, BUDGET_TTL_SECONDS)
        except Exception as exc:
            raise ProviderError("llm budget unavailable") from exc
        if used > self.daily_budget:
            raise ProviderError("llm daily budget exhausted")
        return self.inner.complete(
            prompt,
            facts,
            timeout_seconds=timeout_seconds,
            max_tokens=max_tokens,
        )


def build_provider() -> SummaryProvider:
    """Return the configured provider, or the mock when LLM is off."""

    if not settings.llm_enabled:
        return MockProvider()
    name = (settings.llm_provider or "").strip().lower()
    api_key = (settings.llm_api_key or "").strip()
    if not api_key:
        return MockProvider()
    base_url = (settings.llm_base_url or "").strip()
    model = (settings.llm_model or "").strip()
    inner: SummaryProvider
    if name == "openai":
        inner = OpenAIProvider(
            api_key=api_key,
            model=model or DEFAULT_OPENAI_MODEL,
            base_url=base_url or DEFAULT_OPENAI_BASE_URL,
            reasoning_max_tokens=settings.llm_reasoning_max_tokens,
        )
    elif name == "gemini":
        inner = GeminiProvider(
            api_key=api_key,
            model=model or DEFAULT_GEMINI_MODEL,
            base_url=base_url or DEFAULT_GEMINI_BASE_URL,
        )
    else:
        return MockProvider()
    return BudgetedProvider(inner, settings.llm_daily_budget)
