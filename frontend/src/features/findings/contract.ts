export const severities = [
  "critical",
  "high",
  "warning",
  "medium",
  "low",
  "info",
] as const;
export type Severity = (typeof severities)[number];
export type FindingStatus = string;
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
const timestamp = (value: unknown): value is string =>
  string(value) &&
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(
    value,
  ) &&
  Number.isFinite(Date.parse(value));
const uuid = (value: unknown): value is string =>
  string(value) &&
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
    value,
  );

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
    !["owner", "member", "viewer"].includes(value.role as string)
  ) {
    throw new Error("Invalid session response");
  }
  return { tenant_slug: value.tenant_slug, role: value.role as Role };
}

export function parseFinding(value: unknown): Finding {
  if (
    !object(value) ||
    !uuid(value.id) ||
    !string(value.rule_id) ||
    !Number.isInteger(value.rule_version) ||
    (value.rule_version as number) < 1 ||
    !severities.includes(value.severity as Severity) ||
    !["high", "medium", "low"].includes(value.confidence as string) ||
    typeof value.priority_score !== "number" ||
    !Number.isFinite(value.priority_score) ||
    !string(value.status) ||
    !value.status ||
    !string(value.title) ||
    !string(value.description) ||
    !object(value.evidence) ||
    !object(value.metrics) ||
    !Array.isArray(value.evidence_links) ||
    !value.evidence_links.every(string) ||
    !string(value.dedupe_key) ||
    !timestamp(value.detected_at) ||
    !(value.resolved_at === null || timestamp(value.resolved_at)) ||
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
    id: value.id,
    rule_id: value.rule_id,
    rule_version: value.rule_version,
    severity: value.severity,
    confidence: value.confidence,
    priority_score: value.priority_score,
    status: value.status,
    title: value.title,
    description: value.description,
    evidence: value.evidence,
    metrics: value.metrics,
    dedupe_key: value.dedupe_key,
    detected_at: value.detected_at,
    resolved_at: value.resolved_at,
    action: value.action ?? null,
    falsification: value.falsification ?? null,
    scope: value.scope ?? null,
    evidence_links: value.evidence_links.filter(
      (link) => githubEvidenceUrl(link) !== null,
    ),
  } as Finding;
}

export function parseFindings(value: unknown): Finding[] {
  if (!Array.isArray(value)) throw new Error("Invalid findings response");
  return value.map(parseFinding);
}
