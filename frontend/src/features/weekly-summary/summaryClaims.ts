import type { Citation, WeeklySummaryPayload } from "@/shared/api/types";
import type { BadgeTone } from "@/shared/components/ui/Badge";
import { answerKind } from "@/shared/lib/labels";

const SUMMARY_PREFIX_RE = /^(Weekly summary(?:\s*\((?:template|llm)\))?):\s*/i;
const LEADING_BULLET_RE = /^[-*•]\s+/;
export const CITATION_TOKEN_RE = /\[F\d+\]/g;
const CITATION_ONLY_LINE_RE = /^(?:\[F\d+\]\s*)+[.!?]?$/;
const TRAILING_CITATIONS_RE = /^(?:\s*\[F\d+\])+(?:[.!?])?(?=\s|$)/;
const SAFE_FACT_ID_RE = /^[A-Za-z0-9_-]+$/;
const UNTRUSTED_OPEN = "<untrusted>";
const UNTRUSTED_CLOSE = "</untrusted>";

const RISK_PATTERNS = [
  /^(?:open|acknowledged|resolved)\s+finding\b/i,
  /^finding\s+[a-z0-9_]+/i,
  /\bfinding\b.*\bseverity\b/i,
  /\b(?:stale\s+(?:pull\s+requests?|issues?|prs?)|too\s+many\s+open\s+pull\s+requests?|large\s+pull\s+request\s+approved\s+quickly|module\s+with\s+one\s+author|reviews?\s+concentrated\s+on\s+few\s+people|slow\s+first\s+reviews?|wip\s+limit|single-touch\s+module)\b/i,
  /\b(?:issues?|pull\s+requests?|prs?)\s+(?:is|are)\s+stale\b/i,
];

export const UNAVAILABLE_COPY = "No supported summary claims are available.";

export interface IndexedCitation {
  citation: Citation;
  targetId: string;
}

export type ClaimSection = "delivery" | "risks";

export interface ClassifiedClaim {
  text: string;
  section: ClaimSection;
}

export function answerBadgeTone(
  status: WeeklySummaryPayload["status"],
  provider: string,
): BadgeTone {
  const kind = answerKind(status, provider);
  if (kind === "AI-assisted") return "success";
  if (kind === "Team metrics") return "info";
  return "warning";
}

export function buildCitationIndex(citations: Citation[]): {
  items: IndexedCitation[];
  targetIdByFactId: Map<string, string>;
  citationByFactId: Map<string, Citation>;
} {
  const items: IndexedCitation[] = [];
  const targetIdByFactId = new Map<string, string>();
  const citationByFactId = new Map<string, Citation>();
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
    citationByFactId.set(citation.fact_id, citation);
    items.push({ citation, targetId });
  }

  return { items, targetIdByFactId, citationByFactId };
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

export function parseNarrative(text: string): {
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

export function isSupportedClaim(
  claim: string,
  targetIdByFactId: Map<string, string>,
): boolean {
  const withoutCitations = claim.replace(CITATION_TOKEN_RE, "");
  if (!/\d/.test(withoutCitations)) return true;

  const matches = claim.match(CITATION_TOKEN_RE) ?? [];
  return matches.some((token) => targetIdByFactId.has(token.slice(1, -1)));
}

function isRiskText(text: string): boolean {
  const trimmed = text.trim();
  return RISK_PATTERNS.some((pattern) => pattern.test(trimmed));
}

export function classifyClaimSection(
  claim: string,
  citationByFactId: Map<string, Citation>,
): ClaimSection {
  if (isRiskText(claim)) return "risks";
  const matches = claim.match(CITATION_TOKEN_RE) ?? [];
  for (const token of matches) {
    const citation = citationByFactId.get(token.slice(1, -1));
    if (citation && isRiskText(citation.text)) return "risks";
  }
  return "delivery";
}

export function formatCitationRangeHint(items: IndexedCitation[]): string {
  if (items.length === 0) return "";
  if (items.length === 1) {
    return `Select [${items[0].citation.fact_id}] to highlight source`;
  }
  const first = items[0].citation.fact_id;
  const last = items[items.length - 1].citation.fact_id;
  return `Select [${first}]–[${last}] to highlight source`;
}
