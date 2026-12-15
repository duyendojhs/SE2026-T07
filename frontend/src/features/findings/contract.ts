export const severities = [
  "critical",
  "high",
  "warning",
  "medium",
  "low",
  "info",
] as const;
export type Severity = (typeof severities)[number];
export type FindingStatus = "open" | "acknowledged";
export type Role = "owner" | "member" | "viewer";

export interface Session {
  tenant_slug: string;
  role: Role;
}

export interface Finding {
  id: string;
  rule_id: string;
  rule_version: number;
  severity: Severity;
  confidence: "high" | "medium" | "low";
  priority_score: number;
  status: FindingStatus;
  title: string;
  description: string;
  evidence: Record<string, unknown>;
  metrics: Record<string, unknown>;
  evidence_links: string[];
  dedupe_key: string;
  detected_at: string;
  resolved_at: string | null;
  action: string | null;
  falsification: string | null;
  scope: "team" | "module" | null;
}

const object = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const string = (value: unknown): value is string => typeof value === "string";
const optionalText = (value: unknown): value is string | null | undefined =>
  value === undefined || value === null || string(value);

export function githubEvidenceUrl(value: string): string | null {
  try {
    const url = new URL(value);
    if (
      url.protocol !== "https:" ||
      url.hostname !== "github.com" ||
      url.username ||
      url.password ||
      url.port ||
      url.search ||
      url.hash ||
      !/^\/[\w.-]+\/[\w.-]+\/(pull|issues)\/[1-9]\d*\/?$/.test(url.pathname)
    )
      return null;
    return url.href;
  } catch {
    return null;
  }
}

export function parseSession(value: unknown): Session {
  if (
    !object(value) ||
    !string(value.tenant_slug) ||
    !value.tenant_slug ||
    !["owner", "member", "viewer"].includes(String(value.role))
  ) {
    throw new Error("Invalid session response");
  }
  return { tenant_slug: value.tenant_slug, role: value.role as Role };
}

export function parseFinding(value: unknown): Finding {
  if (
    !object(value) ||
    !string(value.id) ||
    !string(value.rule_id) ||
    !Number.isInteger(value.rule_version) ||
    !severities.includes(value.severity as Severity) ||
    !["high", "medium", "low"].includes(String(value.confidence)) ||
    typeof value.priority_score !== "number" ||
    !Number.isFinite(value.priority_score) ||
    !["open", "acknowledged"].includes(String(value.status)) ||
    !string(value.title) ||
    !string(value.description) ||
    !object(value.evidence) ||
    !object(value.metrics) ||
    !Array.isArray(value.evidence_links) ||
    !value.evidence_links.every(string) ||
    !string(value.dedupe_key) ||
    !string(value.detected_at) ||
    !(value.resolved_at === null || string(value.resolved_at)) ||
    !optionalText(value.action) ||
    !optionalText(value.falsification) ||
    !(
      value.scope === undefined ||
      value.scope === null ||
      value.scope === "team" ||
      value.scope === "module"
    )
  ) {
    throw new Error("Invalid finding response");
  }
  return {
    ...value,
    action: value.action ?? null,
    falsification: value.falsification ?? null,
    scope: value.scope ?? null,
    evidence_links: value.evidence_links.filter(
      (link) => githubEvidenceUrl(link) !== null,
    ),
  } as unknown as Finding;
}

export function parseFindings(value: unknown): Finding[] {
  if (!Array.isArray(value)) throw new Error("Invalid findings response");
  return value.map(parseFinding);
}
