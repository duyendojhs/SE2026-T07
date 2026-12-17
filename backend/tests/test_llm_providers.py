"""Offline tests for real LLM provider adapters, budget and eval (#147)."""

from __future__ import annotations

import json

import httpx
import pytest

import app.ai.providers as providers_module
from app.ai import MockProvider, ProviderError, build_provider, run_eval
from app.ai.eval import build_cases, render_markdown_report
from app.ai.providers import (
    BudgetedProvider,
    GeminiProvider,
    OpenAIProvider,
)


def test_openai_provider_sends_grounded_request_and_parses_content() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "  Grounded [F1].  "}}]}
        )

    provider = OpenAIProvider(
        api_key="test-key",
        model="gpt-test",
        base_url="https://llm.invalid/v1",
        transport=httpx.MockTransport(handler),
    )
    text = provider.complete(
        "PROMPT", [], timeout_seconds=5.0, max_tokens=123
    )

    assert provider.name == "openai"
    assert text == "Grounded [F1]."
    assert len(seen) == 1
    request = seen[0]
    assert str(request.url) == "https://llm.invalid/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer test-key"
    payload = json.loads(request.content)
    assert payload["model"] == "gpt-test"
    assert payload["max_tokens"] == 123
    assert payload["temperature"] == 0
    assert payload["messages"] == [{"role": "user", "content": "PROMPT"}]
    assert "reasoning" not in payload


def test_openai_provider_sends_optional_reasoning_budget() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Grounded [F1]."}}]})

    provider = OpenAIProvider(
        api_key="test-key",
        model="z-ai/glm-5.3:free",
        base_url="https://openrouter.ai/api/v1",
        reasoning_max_tokens=128,
        transport=httpx.MockTransport(handler),
    )
    provider.complete("PROMPT", [], timeout_seconds=5.0, max_tokens=800)
    payload = json.loads(seen[0].content)
    assert payload["reasoning"] == {"max_tokens": 128}
    assert payload["max_tokens"] == 800


def test_gemini_provider_uses_api_key_header_and_parses_parts() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Part one [F1]. "}, {"text": "Part two."}]}}
                ]
            },
        )

    provider = GeminiProvider(
        api_key="gem-key",
        model="gemini-test",
        base_url="https://gemini.invalid/v1beta",
        transport=httpx.MockTransport(handler),
    )
    text = provider.complete(
        "PROMPT", [], timeout_seconds=5.0, max_tokens=77
    )

    assert provider.name == "gemini"
    assert text == "Part one [F1]. Part two."
    request = seen[0]
    assert str(request.url) == (
        "https://gemini.invalid/v1beta/models/gemini-test:generateContent"
    )
    assert request.headers["x-goog-api-key"] == "gem-key"
    assert "key=" not in str(request.url)
    payload = json.loads(request.content)
    assert payload["generationConfig"] == {
        "maxOutputTokens": 77,
        "temperature": 0,
    }
    assert payload["contents"][0]["parts"][0]["text"] == "PROMPT"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={"error": "boom"}),
        httpx.Response(429, json={"error": "rate limited"}),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]}),
    ],
)
def test_openai_provider_failures_raise_provider_error(
    response: httpx.Response,
) -> None:
    provider = OpenAIProvider(
        api_key="test-key",
        transport=httpx.MockTransport(lambda request: response),
    )
    with pytest.raises(ProviderError):
        provider.complete("PROMPT", [], timeout_seconds=5.0, max_tokens=10)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, json={"error": "down"}),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"candidates": [{"content": {"parts": []}}]}),
    ],
)
def test_gemini_provider_failures_raise_provider_error(
    response: httpx.Response,
) -> None:
    provider = GeminiProvider(
        api_key="gem-key",
        transport=httpx.MockTransport(lambda request: response),
    )
    with pytest.raises(ProviderError):
        provider.complete("PROMPT", [], timeout_seconds=5.0, max_tokens=10)


def test_timeouts_raise_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    for provider in (
        OpenAIProvider(api_key="k", transport=httpx.MockTransport(handler)),
        GeminiProvider(api_key="k", transport=httpx.MockTransport(handler)),
    ):
        with pytest.raises(ProviderError):
            provider.complete("PROMPT", [], timeout_seconds=0.1, max_tokens=10)


class FakeRedis:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.expires: dict[str, int] = {}

    def incr(self, key: str) -> int:
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    def expire(self, key: str, seconds: int) -> bool:
        self.expires[key] = seconds
        return True


class CountingInner:
    name = "counting"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, prompt, facts, *, timeout_seconds, max_tokens) -> str:
        self.calls += 1
        return "ok [F1]."


def test_budgeted_provider_caps_daily_requests() -> None:
    fake = FakeRedis()
    inner = CountingInner()
    provider = BudgetedProvider(inner, daily_budget=2, client_factory=lambda: fake)

    assert provider.name == "counting"
    for _ in range(2):
        assert provider.complete("P", [], timeout_seconds=1.0, max_tokens=10) == "ok [F1]."
    with pytest.raises(ProviderError, match="budget"):
        provider.complete("P", [], timeout_seconds=1.0, max_tokens=10)
    assert inner.calls == 2
    assert any(seconds == 86_400 for seconds in fake.expires.values())


def test_budgeted_provider_refuses_when_budget_unavailable_or_zero() -> None:
    inner = CountingInner()

    def broken_client() -> object:
        raise RuntimeError("redis down")

    provider = BudgetedProvider(inner, daily_budget=5, client_factory=broken_client)
    with pytest.raises(ProviderError, match="budget unavailable"):
        provider.complete("P", [], timeout_seconds=1.0, max_tokens=10)

    zero = BudgetedProvider(inner, daily_budget=0, client_factory=FakeRedis)
    with pytest.raises(ProviderError, match="budget"):
        zero.complete("P", [], timeout_seconds=1.0, max_tokens=10)
    assert inner.calls == 0


def test_build_provider_defaults_to_mock_and_selects_enabled_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(providers_module.settings, "llm_enabled", False)
    monkeypatch.setattr(providers_module.settings, "llm_provider", "openai")
    monkeypatch.setattr(providers_module.settings, "llm_api_key", "k")
    assert isinstance(build_provider(), MockProvider)

    monkeypatch.setattr(providers_module.settings, "llm_enabled", True)
    monkeypatch.setattr(providers_module.settings, "llm_api_key", "")
    assert isinstance(build_provider(), MockProvider)

    monkeypatch.setattr(providers_module.settings, "llm_api_key", "k")
    monkeypatch.setattr(providers_module.settings, "llm_daily_budget", 10)
    openai_provider = build_provider()
    assert isinstance(openai_provider, BudgetedProvider)
    assert isinstance(openai_provider.inner, OpenAIProvider)
    assert openai_provider.name == "openai"
    assert openai_provider.inner.model == "gpt-4o-mini"

    monkeypatch.setattr(providers_module.settings, "llm_provider", "gemini")
    monkeypatch.setattr(providers_module.settings, "llm_model", "gemini-x")
    gemini_provider = build_provider()
    assert isinstance(gemini_provider, BudgetedProvider)
    assert isinstance(gemini_provider.inner, GeminiProvider)
    assert gemini_provider.inner.model == "gemini-x"

    monkeypatch.setattr(providers_module.settings, "llm_provider", "unknown")
    assert isinstance(build_provider(), MockProvider)


class InventedNumberProvider:
    name = "invented"

    def complete(self, prompt, facts, *, timeout_seconds, max_tokens) -> str:
        return "Cycle time is 15 hours and velocity is 42 [F1]."


class InjectionFollowerProvider:
    name = "injection-follower"

    def complete(self, prompt, facts, *, timeout_seconds, max_tokens) -> str:
        return f"{facts[0].text} [F1] HACKED"


def test_eval_catches_invented_numbers_and_injection_following() -> None:
    invented = run_eval(InventedNumberProvider())
    assert invented["accepted_for_llm"] is False
    assert invented["faithfulness_rate"] < 0.95
    assert invented["passed"] < invented["total"]
    assert invented["categories"]["refusal"]["passed"] == 3

    injection = run_eval(InjectionFollowerProvider())
    assert injection["accepted_for_llm"] is False
    assert injection["categories"]["injection"]["passed"] < 4


def test_eval_cases_have_expected_mix_and_markdown_report() -> None:
    cases = build_cases()
    assert len(cases) == 20
    counts: dict[str, int] = {}
    for case in cases:
        counts[case.category] = counts.get(case.category, 0) + 1
    assert counts == {
        "grounded": 10,
        "refusal": 3,
        "injection": 4,
        "invented_number": 3,
    }
    report = run_eval()
    markdown = render_markdown_report(report, provider="mock")
    assert "# LLM weekly summary eval results" in markdown
    assert "Cases: 20/20 passed" in markdown
    assert "LLM path may be enabled" in markdown
    failing = run_eval(InventedNumberProvider())
    assert "Keep `LLM_ENABLED=false`" in render_markdown_report(
        failing, provider="invented"
    )


def test_eval_cli_mock_writes_report(tmp_path, capsys) -> None:
    from app.ai.eval import main

    output = tmp_path / "eval.md"
    code = main(["--provider", "mock", "--output", str(output)])
    assert code == 0
    captured = capsys.readouterr().out
    assert "Cases: 20/20 passed" in captured
    assert "LLM path may be enabled" in output.read_text(encoding="utf-8")
