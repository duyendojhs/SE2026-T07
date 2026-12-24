"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { useApi } from "@/shared/api/useApi";
import type { Citation, WeeklySummaryPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { FactsQaPanel } from "./FactsQaPanel";

const STATUS_LABEL: Record<WeeklySummaryPayload["status"], string> = {
  llm: "LLM",
  template: "Template",
  refusal: "Refusal",
};

const STATUS_CLASS: Record<WeeklySummaryPayload["status"], string> = {
  llm: "bg-emerald-100 text-emerald-900",
  template: "bg-blue-100 text-blue-900",
  refusal: "bg-slate-200 text-slate-900",
};

const SUMMARY_PREFIX_RE = /^(Weekly summary(?:\s*\((?:template|llm)\))?):\s*/i;
const LEADING_BULLET_RE = /^[-*•]\s+/;
const CITATION_TOKEN_RE = /\[F\d+\]/g;
const CITATION_ONLY_LINE_RE = /^(?:\[F\d+\]\s*)+[.!?]?$/;
const TRAILING_CITATIONS_RE = /^(?:\s*\[F\d+\])+(?:[.!?])?(?=\s|$)/;
const SAFE_FACT_ID_RE = /^[A-Za-z0-9_-]+$/;
const UNTRUSTED_OPEN = "<untrusted>";
const UNTRUSTED_CLOSE = "</untrusted>";
const UNAVAILABLE_COPY = "No supported summary claims are available.";

interface IndexedCitation {
  citation: Citation;
  targetId: string;
}

function buildCitationIndex(citations: Citation[]): {
  items: IndexedCitation[];
  targetIdByFactId: Map<string, string>;
} {
  const items: IndexedCitation[] = [];
  const targetIdByFactId = new Map<string, string>();
  const usedIds = new Set<string>();

  for (let index = 0; index < citations.length; index += 1) {
    const citation = citations[index];
    if (targetIdByFactId.has(citation.fact_id)) continue;

    const baseId = SAFE_FACT_ID_RE.test(citation.fact_id)
      ? `summary-fact-${citation.fact_id}`
      : `summary-fact-item-${index + 1}`;
    let targetId = baseId;
    let suffix = 2;
    while (usedIds.has(targetId)) {
      targetId = `${baseId}-${suffix}`;
      suffix += 1;
    }

    usedIds.add(targetId);
    targetIdByFactId.set(citation.fact_id, targetId);
    items.push({ citation, targetId });
  }

  return { items, targetIdByFactId };
}

function isSentenceBoundary(line: string, index: number): boolean {
  const char = line[index];
  if (char === ";") return true;
  if (char !== "." && char !== "!" && char !== "?") return false;
  if (char === ".") {
    const prev = index > 0 ? line[index - 1] : "";
    const next = index + 1 < line.length ? line[index + 1] : "";
    if (/\d/.test(prev) && /\d/.test(next)) return false;
  }
  return index + 1 === line.length || /\s/.test(line[index + 1]);
}

function splitLineIntoClaims(line: string): string[] {
  const claims: string[] = [];
  let start = 0;
  let index = 0;

  while (index < line.length) {
    // Keep backend-delimited untrusted finding titles intact if they contain punctuation.
    if (line.startsWith(UNTRUSTED_OPEN, index)) {
      const closeIndex = line.indexOf(
        UNTRUSTED_CLOSE,
        index + UNTRUSTED_OPEN.length,
      );
      if (closeIndex !== -1) {
        index = closeIndex + UNTRUSTED_CLOSE.length;
        continue;
      }
    }

    if (isSentenceBoundary(line, index)) {
      let end = index + 1;
      // Backend template appends citations after fact.text punctuation (e.g., "1.5 hours. [F1]").
      const trailing = line.slice(end).match(TRAILING_CITATIONS_RE);
      if (trailing) {
        end += trailing[0].length;
      }
      const claim = line.slice(start, end).trim();
      if (claim) claims.push(claim);
      while (end < line.length && /\s/.test(line[end])) {
        end += 1;
      }
      start = end;
      index = end;
      continue;
    }

    index += 1;
  }

  const tail = line.slice(start).trim();
  if (tail) claims.push(tail);
  return claims;
}

function parseNarrative(text: string): {
  prefix: string | null;
  claims: string[];
} {
  const trimmed = text.trim();
  if (!trimmed) return { prefix: null, claims: [] };

  let prefix: string | null = null;
  let body = trimmed;
  const prefixMatch = trimmed.match(SUMMARY_PREFIX_RE);
  if (prefixMatch) {
    prefix = `${prefixMatch[1]}:`;
    body = trimmed.slice(prefixMatch[0].length);
  }

  const claims: string[] = [];
  let canAttachCitation = false;
  for (const rawLine of body.split(/\r?\n/)) {
    const cleaned = rawLine.trim().replace(LEADING_BULLET_RE, "").trim();
    if (!cleaned) {
      canAttachCitation = false;
      continue;
    }
    if (CITATION_ONLY_LINE_RE.test(cleaned)) {
      if (canAttachCitation && claims.length > 0) {
        claims[claims.length - 1] = `${claims[claims.length - 1]} ${cleaned}`;
      } else {
        // Discard orphan citation-only lines with no immediately preceding claim.
        canAttachCitation = false;
      }
      continue;
    }
    const lineClaims = splitLineIntoClaims(cleaned);
    claims.push(...lineClaims);
    canAttachCitation = lineClaims.length > 0;
  }

  return { prefix, claims };
}

function isSupportedClaim(
  claim: string,
  targetIdByFactId: Map<string, string>,
): boolean {
  const withoutCitations = claim.replace(CITATION_TOKEN_RE, "");
  if (!/\d/.test(withoutCitations)) return true;

  const matches = claim.match(CITATION_TOKEN_RE) ?? [];
  return matches.some((token) => targetIdByFactId.has(token.slice(1, -1)));
}

function renderClaimWithCitations(
  claim: string,
  targetIdByFactId: Map<string, string>,
  claimIndex: number,
): ReactNode[] {
  const nodes: ReactNode[] = [];
  const regex = new RegExp(CITATION_TOKEN_RE.source, "g");
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = regex.exec(claim)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(claim.slice(lastIndex, match.index));
    }
    const token = match[0];
    const factId = token.slice(1, -1);
    const targetId = targetIdByFactId.get(factId);
    if (targetId) {
      nodes.push(
        <a
          key={`${claimIndex}-${match.index}-${factId}`}
          href={`#${targetId}`}
          aria-label={`Citation [${factId}]`}
          className="font-semibold text-[var(--primary)] underline underline-offset-2"
        >
          {token}
        </a>,
      );
    } else {
      nodes.push(token);
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < claim.length) {
    nodes.push(claim.slice(lastIndex));
  }

  return nodes;
}

function WeeklySummaryContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<WeeklySummaryPayload>(
    `/api/v1/tenants/${slug}/weekly-summary`,
  );
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const noDataRef = useRef<HTMLParagraphElement>(null);
  const pendingRetryFocusRef = useRef(false);

  useEffect(() => {
    pendingRetryFocusRef.current = false;
  }, [slug]);

  useEffect(() => {
    if (!pendingRetryFocusRef.current || loading) return;
    pendingRetryFocusRef.current = false;
    if (error) {
      retryButtonRef.current?.focus();
    } else if (data) {
      contentRef.current?.focus();
    } else {
      noDataRef.current?.focus();
    }
  }, [data, error, loading]);

  function handleRetry(): void {
    pendingRetryFocusRef.current = true;
    reload();
  }

  if (loading) return <p role="status">Loading weekly summary…</p>;
  if (error) {
    return (
      <Panel>
        <p role="alert" className="break-words [overflow-wrap:anywhere]">
          {error}
        </p>
        <button
          ref={retryButtonRef}
          type="button"
          onClick={handleRetry}
          className="mt-4 rounded border border-[#7c8aa0] px-4 py-2"
        >
          Retry
        </button>
      </Panel>
    );
  }
  if (!data) {
    return (
      <Panel>
        <p ref={noDataRef} tabIndex={-1}>
          No summary available.
        </p>
      </Panel>
    );
  }

  const { items: citationItems, targetIdByFactId } = buildCitationIndex(
    data.citations,
  );
  const { prefix, claims } = parseNarrative(data.text);
  const supportedClaims = claims.filter((claim) =>
    isSupportedClaim(claim, targetIdByFactId),
  );

  return (
    <div ref={contentRef} tabIndex={-1} className="space-y-6 rounded">
      <Panel>
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <span
            className={`rounded px-2 py-1 text-xs font-semibold ${STATUS_CLASS[data.status]}`}
            data-testid="summary-status"
          >
            {STATUS_LABEL[data.status]}
          </span>
          <span className="muted min-w-0 break-words text-sm [overflow-wrap:anywhere]">
            Provider: {data.provider}
          </span>
        </div>
        {data.status === "refusal" ? (
          <p
            className="mt-4 break-words leading-relaxed [overflow-wrap:anywhere]"
            data-testid="summary-text"
          >
            {data.text}
          </p>
        ) : supportedClaims.length === 0 ? (
          <p className="mt-4 leading-relaxed" data-testid="summary-text">
            {UNAVAILABLE_COPY}
          </p>
        ) : (
          <div className="mt-4 space-y-2" data-testid="summary-text">
            {prefix ? <p className="text-sm font-medium">{prefix}</p> : null}
            <ul className="list-disc space-y-2 pl-5 leading-relaxed">
              {supportedClaims.map((claim, index) => (
                <li
                  key={`${index}-${claim}`}
                  className="break-words [overflow-wrap:anywhere]"
                >
                  {renderClaimWithCitations(claim, targetIdByFactId, index)}
                </li>
              ))}
            </ul>
          </div>
        )}
      </Panel>
      <Panel>
        <h2 className="text-xl font-semibold">Citations</h2>
        {citationItems.length === 0 ? (
          <p className="muted mt-3">No facts were cited in this summary.</p>
        ) : (
          <ul className="mt-3 space-y-2" data-testid="citations-list">
            {citationItems.map(({ citation, targetId }) => (
              <li
                key={citation.fact_id}
                id={targetId}
                tabIndex={-1}
                className="scroll-mt-6 break-words rounded px-2 py-1 text-sm [overflow-wrap:anywhere] focus:bg-[var(--primary-soft)] focus:outline focus:outline-2 focus:outline-[var(--primary)] target:bg-[var(--primary-soft)] target:ring-2 target:ring-[var(--primary)]"
              >
                <span className="font-semibold">[{citation.fact_id}]</span>{" "}
                {citation.text}
              </li>
            ))}
          </ul>
        )}
        <p className="muted mt-4 text-sm">
          The summary only interprets code-computed facts. It never names a
          person and falls back to a deterministic template when the model is
          unavailable or invalid.
        </p>
      </Panel>
      <FactsQaPanel slug={slug} />
    </div>
  );
}

export function WeeklySummaryView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <WeeklySummaryContent slug={slug} />}
    </RequireTenant>
  );
}
