"""Weekly summary service and eval tests (issue #55 PR B)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.ai import MockProvider, ProviderError, generate_weekly_summary, run_eval
from app.metrics import PrFact, team_snapshot

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def sample_metrics():
    prs = [
        PrFact(
            number=1,
            state="closed",
            is_draft=False,
            created_at=AS_OF - timedelta(days=30),
            merged_at=AS_OF - timedelta(days=30) + timedelta(hours=15),
        )
    ]
    return team_snapshot(prs, [], [], AS_OF)


class RecordingProvider:
    name = "recording"

    def __init__(self, output: str = "Cycle time is 15 hours [F1].") -> None:
        self.output = output
        self.calls = 0
        self.timeout_seen: float | None = None

    def complete(self, prompt, facts, *, timeout_seconds, max_tokens):
        self.calls += 1
        self.timeout_seen = timeout_seconds
        return self.output


class FailingProvider:
    name = "failing"

    def complete(self, prompt, facts, *, timeout_seconds, max_tokens):
        raise ProviderError("provider unavailable")


def test_mock_provider_path_returns_grounded_summary() -> None:
    result = generate_weekly_summary(sample_metrics(), [], provider=MockProvider())
    assert result.status == "template"
    assert result.provider == "mock"
    assert "[F1]" in result.text
    assert result.validation_errors == ()


def test_no_facts_refuses_without_calling_provider() -> None:
    provider = RecordingProvider()
    result = generate_weekly_summary([], [], provider=provider)
    assert result.status == "refusal"
    assert "not enough data" in result.text
    assert provider.calls == 0


def test_provider_failure_returns_template_summary() -> None:
    result = generate_weekly_summary(sample_metrics(), [], provider=FailingProvider())
    assert result.status == "template"
    assert result.text.startswith("Weekly summary: The median")
    assert result.validation_errors == ("provider_failure",)


def test_invalid_provider_output_falls_back_to_template() -> None:
    provider = RecordingProvider(output="Improved by 42 percent [F1].")
    result = generate_weekly_summary(sample_metrics(), [], provider=provider)
    assert result.status == "template"
    assert any("unsourced number: 42" in error for error in result.validation_errors)


def test_week_label_numbers_are_trusted_context_not_invented() -> None:
    provider = RecordingProvider(output="Week grounded-01: cycle time is 15 hours [F1].")
    result = generate_weekly_summary(
        sample_metrics(), [], provider=provider, week_label="grounded-01"
    )
    assert result.status == "llm"
    assert result.validation_errors == ()


def test_invented_number_still_rejected_when_week_label_has_numbers() -> None:
    provider = RecordingProvider(output="Week grounded-01: cycle time improved 42 percent [F1].")
    result = generate_weekly_summary(
        sample_metrics(), [], provider=provider, week_label="grounded-01"
    )
    assert result.status == "template"
    assert any("unsourced number: 42" in e for e in result.validation_errors)


def test_timeout_cap_is_enforced() -> None:
    provider = RecordingProvider()
    generate_weekly_summary(sample_metrics(), [], provider=provider, timeout_seconds=3.5)
    assert provider.timeout_seen == 3.5
    with pytest.raises(ValueError, match="timeout_seconds"):
        generate_weekly_summary([], [], timeout_seconds=0)
    with pytest.raises(ValueError, match="timeout_seconds"):
        generate_weekly_summary([], [], timeout_seconds=999)


def test_eval_20_cases_pass_with_recorded_targets() -> None:
    report = run_eval()
    assert report["total"] == 20
    assert report["passed"] == 20
    assert report["faithfulness_rate"] == 1.0
    assert report["citation_rate"] == 1.0
    assert report["refusal_rate"] == 1.0
    assert report["accepted_for_llm"] is True
    assert report["targets"]["status"].startswith("recorded defaults")
    statuses = [case["status"] for case in report["cases"]]
    assert statuses.count("refusal") == 3
    assert report["categories"] == {
        "grounded": {"total": 10, "passed": 10},
        "refusal": {"total": 3, "passed": 3},
        "injection": {"total": 4, "passed": 4},
        "invented_number": {"total": 3, "passed": 3},
    }
