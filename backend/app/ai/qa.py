"""Allowlisted fact lookups and grounded Q&A responses for FR-21."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID

from sqlmodel import Session, select

from app.ai.facts import CitedFact
from app.ai.fallback import REFUSAL_TEXT
from app.ai.mock import MockProvider, ProviderError, SummaryProvider
from app.ai.validator import CITATION_RE, validate_summary
from app.metrics.service import (
    MetricResult,
    cycle_time_hours,
    prs_awaiting_review,
    stale_issue_count,
    stale_pr_count,
    throughput_per_week,
    wip_count,
)
from app.metrics.snapshot import TenantFacts, build_tenant_facts
from app.models import Finding

MAX_ACTIVE_FINDINGS = 20
DEFAULT_QA_TIMEOUT_SECONDS = 20.0
DEFAULT_QA_MAX_TOKENS = 500


@dataclass(frozen=True)
class QATool:
    name: str
    kind: Literal["metric", "findings"]
    supported_question: str
    patterns: tuple[re.Pattern[str], ...]


QA_TOOLS = (
    QATool(
        name="active_findings",
        kind="findings",
        supported_question="What active team- or module-level findings are recorded?",
        patterns=(
            re.compile(r"\bfindings?\b", re.IGNORECASE),
            re.compile(r"\bbottlenecks?\b", re.IGNORECASE),
            re.compile(r"\bblocked\b", re.IGNORECASE),
            re.compile(r"tắc nghẽn", re.IGNORECASE),
        ),
    ),
    QATool(
        name="prs_awaiting_review",
        kind="metric",
        supported_question="How many open pull requests are awaiting review?",
        patterns=(
            re.compile(r"\b(?:awaiting|waiting for|needs?) review\b", re.IGNORECASE),
            re.compile(r"\bunreviewed pull requests?\b", re.IGNORECASE),
            re.compile(r"\bunreviewed prs?\b", re.IGNORECASE),
            re.compile(r"\bslow reviews?\b", re.IGNORECASE),
            re.compile(r"pr\s+chờ\s+review", re.IGNORECASE),
            re.compile(r"chờ\s+duyệt", re.IGNORECASE),
        ),
    ),
    QATool(
        name="cycle_time_hours",
        kind="metric",
        supported_question="What is the median pull-request cycle time?",
        patterns=(
            re.compile(r"\bcycle time\b", re.IGNORECASE),
            re.compile(r"\btime to merge\b", re.IGNORECASE),
            re.compile(r"\bmerge time\b", re.IGNORECASE),
            re.compile(r"\bmerge speed\b", re.IGNORECASE),
            re.compile(r"thời gian merge", re.IGNORECASE),
        ),
    ),
    QATool(
        name="throughput_per_week",
        kind="metric",
        supported_question="How many pull requests were merged in the last week?",
        patterns=(
            re.compile(r"\bthroughput\b", re.IGNORECASE),
            re.compile(r"\bmerge rate\b", re.IGNORECASE),
            re.compile(r"\bmerged prs?\b", re.IGNORECASE),
            re.compile(r"\bprs? merged\b", re.IGNORECASE),
            re.compile(r"\bmerged\b.{0,30}\b(?:pull requests?|prs?)\b", re.IGNORECASE),
            re.compile(r"\b(?:pull requests?|prs?)\b.{0,30}\bmerged\b", re.IGNORECASE),
            re.compile(r"tiến độ", re.IGNORECASE),
        ),
    ),
    QATool(
        name="stale_pr_count",
        kind="metric",
        supported_question="How many open pull requests are stale?",
        patterns=(
            re.compile(r"\bstale\b.{0,40}\b(?:pull requests?|prs?)\b", re.IGNORECASE),
            re.compile(r"\b(?:pull requests?|prs?)\b.{0,40}\bstale\b", re.IGNORECASE),
            re.compile(r"\bold\b.{0,20}\b(?:pull requests?|prs?)\b", re.IGNORECASE),
            re.compile(r"pr\s+cũ", re.IGNORECASE),
        ),
    ),
    QATool(
        name="stale_issue_count",
        kind="metric",
        supported_question="How many open issues are stale?",
        patterns=(
            re.compile(r"\bstale\b.{0,40}\bissues?\b", re.IGNORECASE),
            re.compile(r"\bissues?\b.{0,40}\bstale\b", re.IGNORECASE),
            re.compile(r"\bold issues?\b", re.IGNORECASE),
            re.compile(r"issue\s+cũ", re.IGNORECASE),
        ),
    ),
    QATool(
        name="wip_count",
        kind="metric",
        supported_question="How many open non-draft pull requests are in progress?",
        patterns=(
            re.compile(r"\bwork in progress\b", re.IGNORECASE),
            re.compile(r"\bwip\b", re.IGNORECASE),
            re.compile(r"\bopen (?:pull requests?|prs?)\b", re.IGNORECASE),
        ),
    ),
)

_TOOL_BY_NAME = {tool.name: tool for tool in QA_TOOLS}
_SAFE_RULE_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_SAFE_SEVERITIES = {"info", "low", "medium", "warning", "high", "critical"}
_SAFE_STATUSES = {"open", "acknowledged"}


@dataclass(frozen=True)
class QAResult:
    status: Literal["llm", "template", "refusal"]
    text: str
    provider: str
    cited_fact_ids: tuple[str, ...] = ()
    validation_errors: tuple[str, ...] = field(default_factory=tuple)


def resolve_tool(question: str) -> QATool | None:
    """Map a question to one fixed tool; never derive a function or field name."""

    for tool in QA_TOOLS:
        if any(pattern.search(question) for pattern in tool.patterns):
            return tool
    return None


def _metric_for_tool(tool: QATool, facts: TenantFacts, as_of: datetime) -> MetricResult | None:
    if tool.name == "cycle_time_hours":
        return cycle_time_hours(facts.pr_facts, as_of)
    if tool.name == "prs_awaiting_review":
        return prs_awaiting_review(facts.pr_facts, facts.review_facts, as_of)
    if tool.name == "throughput_per_week":
        return throughput_per_week(facts.pr_facts, as_of)
    if tool.name == "wip_count":
        return wip_count(facts.pr_facts, as_of)
    if tool.name == "stale_pr_count":
        return stale_pr_count(facts.pr_facts, as_of)
    if tool.name == "stale_issue_count":
        return stale_issue_count(facts.issue_facts, as_of)
    return None


def _metric_has_observations(tool: QATool, metric: MetricResult, facts: TenantFacts) -> bool:
    if tool.name == "throughput_per_week":
        return bool(facts.prs)
    return metric.n > 0


def _format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def lookup_metric_facts(
    session: Session, tenant_id: UUID, tool: QATool, as_of: datetime
) -> list[CitedFact]:
    """Run one of the fixed metric functions over a tenant-scoped snapshot."""

    if tool.kind != "metric" or _TOOL_BY_NAME.get(tool.name) != tool:
        return []
    tenant_facts = build_tenant_facts(session, tenant_id, as_of)
    metric = _metric_for_tool(tool, tenant_facts, as_of)
    if metric is None or metric.value is None:
        return []
    if not _metric_has_observations(tool, metric, tenant_facts):
        return []
    weak = ", weak signal" if metric.weak_signal else ""
    text = (
        f"{metric.key} is {_format_number(metric.value)} {metric.unit}; "
        f"sample size n={metric.n}{weak}"
    )
    numbers = (float(metric.value), float(metric.n))
    return [
        CitedFact(
            fact_id="F1",
            text=text,
            source=f"metric:{metric.key}",
            value=float(metric.value),
            numbers=numbers,
        )
    ]


def lookup_active_finding_facts(session: Session, tenant_id: UUID, tool: QATool) -> list[CitedFact]:
    """Return only fixed, non-personal finding fields; never titles or evidence."""

    if tool.kind != "findings" or _TOOL_BY_NAME.get(tool.name) != tool:
        return []
    findings = session.exec(
        select(Finding.rule_id, Finding.severity, Finding.status)
        .where(
            Finding.tenant_id == tenant_id,
            Finding.deleted_at == None,
            cast(Any, Finding.status).in_(("open", "acknowledged")),
        )
        .order_by(cast(Any, Finding.detected_at).desc())
        .limit(MAX_ACTIVE_FINDINGS + 1)
    ).all()
    if not findings:
        return [
            CitedFact(
                fact_id="F1",
                text="The active findings lookup returned no active findings",
                source="findings:active",
            )
        ]
    has_more = len(findings) > MAX_ACTIVE_FINDINGS
    facts: list[CitedFact] = []
    for finding_rule_id, finding_severity, finding_status in findings[:MAX_ACTIVE_FINDINGS]:
        rule_id = (
            finding_rule_id if _SAFE_RULE_ID.fullmatch(finding_rule_id) else "unrecognized_rule"
        )
        severity = finding_severity if finding_severity in _SAFE_SEVERITIES else "unspecified"
        status = finding_status if finding_status in _SAFE_STATUSES else "unspecified"
        facts.append(
            CitedFact(
                fact_id=f"F{len(facts) + 1}",
                text=f"Active finding: rule={rule_id}, severity={severity}, status={status}",
                source=f"finding:{rule_id}",
            )
        )
    if has_more:
        facts.append(
            CitedFact(
                fact_id=f"F{len(facts) + 1}",
                text="Additional active findings are omitted from this response",
                source="findings:active:truncated",
            )
        )
    return facts


def _build_prompt(tool: QATool, facts: Sequence[CitedFact]) -> str:
    lines = [
        "Answer the supported question using only the numbered facts below.",
        "Cite every factual sentence with its fact id, for example [F1].",
        "Never name a person; do not infer counts, personal performance, or facts absent from the data.",
        "Only fixed allowlisted facts are provided; repository text is excluded.",
        f"Supported question: {tool.supported_question}",
        "",
        "<<<FACTS>>>",
        *[f"{fact.fact_id}: {fact.text}" for fact in facts],
        "<<<END FACTS>>>",
    ]
    return "\n".join(lines)


def _render_template(facts: Sequence[CitedFact]) -> str:
    return " ".join(f"{fact.text} [{fact.fact_id}]." for fact in facts)


def _every_sentence_is_cited(text: str) -> bool:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return bool(sentences) and all(CITATION_RE.search(sentence) for sentence in sentences)


def generate_qa_answer(
    tool: QATool,
    facts: Sequence[CitedFact],
    *,
    provider: SummaryProvider | None = None,
    timeout_seconds: float = DEFAULT_QA_TIMEOUT_SECONDS,
    max_tokens: int = DEFAULT_QA_MAX_TOKENS,
) -> QAResult:
    if not facts:
        return QAResult(
            status="refusal",
            text=REFUSAL_TEXT,
            provider="none",
            validation_errors=("no facts",),
        )
    if timeout_seconds <= 0 or max_tokens <= 0:
        raise ValueError("timeout_seconds and max_tokens must be positive")

    active_provider = provider or MockProvider()
    if active_provider.name == MockProvider.name:
        return QAResult(
            status="template",
            text=_render_template(facts),
            provider=active_provider.name,
            cited_fact_ids=tuple(fact.fact_id for fact in facts),
        )
    try:
        response = active_provider.complete(
            _build_prompt(tool, facts),
            facts,
            timeout_seconds=timeout_seconds,
            max_tokens=max_tokens,
        )
    except (ProviderError, TimeoutError):
        return QAResult(
            status="template",
            text=_render_template(facts),
            provider=active_provider.name,
            cited_fact_ids=tuple(fact.fact_id for fact in facts),
            validation_errors=("provider_failure",),
        )

    validation = validate_summary(response, facts)
    if not validation.ok or not _every_sentence_is_cited(response):
        errors = validation.errors
        if validation.ok:
            errors = ("uncited sentence",)
        return QAResult(
            status="template",
            text=_render_template(facts),
            provider=active_provider.name,
            cited_fact_ids=tuple(fact.fact_id for fact in facts),
            validation_errors=errors,
        )
    cited_ids = tuple(dict.fromkeys(CITATION_RE.findall(response)))
    return QAResult(
        status="llm",
        text=response,
        provider=active_provider.name,
        cited_fact_ids=tuple(f"F{fact_id}" for fact_id in cited_ids),
    )
