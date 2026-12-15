import { describe, expect, it } from "vitest";
import {
  githubEvidenceUrl,
  parseFinding,
  parseFindings,
  parseSession,
} from "@/features/findings/contract";

const finding = {
  id: "11111111-1111-4111-8111-111111111111",
  rule_id: "stale_pr",
  rule_version: 1,
  severity: "warning",
  confidence: "medium",
  priority_score: 65,
  status: "open",
  title: "Team finding",
  description: "Team-level description",
  evidence: { stale_pr_count: 0 },
  metrics: { stale_pr_count: null },
  evidence_links: [],
  dedupe_key: "internal",
  detected_at: "2026-12-10T00:00:00Z",
  resolved_at: null,
};

describe("Findings contract", () => {
  it("accepts existing fields without inventing proposed text", () => {
    expect(parseFinding(finding)).toMatchObject({
      action: null,
      falsification: null,
      scope: null,
    });
    expect(parseFindings([finding])).toHaveLength(1);
  });
  it("rejects malformed response and unsafe source links", () => {
    expect(() => parseFindings({ findings: [] })).toThrow();
    expect(parseFinding({ ...finding, status: "resolved" }).status).toBe(
      "resolved",
    );
    expect(() => parseFinding({ ...finding, status: 1 })).toThrow();
    expect(() => parseFinding({ ...finding, id: "1" })).toThrow();
    expect(() => parseFinding({ ...finding, rule_version: 0 })).toThrow();
    expect(() =>
      parseFinding({ ...finding, detected_at: "not a date" }),
    ).toThrow();
    expect(() =>
      parseFinding({ ...finding, confidence: { toString: () => "high" } }),
    ).toThrow();
    expect(
      parseFinding({ ...finding, private_field: "secret" }),
    ).not.toHaveProperty("private_field");
    expect(
      githubEvidenceUrl("https://github.com/synthetic/team-repo/pull/12"),
    ).toBeTruthy();
    expect(githubEvidenceUrl("https://evil.example/pull/12")).toBeNull();
    expect(
      parseFinding({
        ...finding,
        evidence_links: ["https://evil.example/pull/12"],
      }).evidence_links,
    ).toEqual([]);
  });
  it("requires a real tenant slug and known role", () => {
    expect(
      parseSession({ tenant_slug: "synthetic-team", role: "viewer" }).role,
    ).toBe("viewer");
    expect(() => parseSession({ tenant_slug: "", role: "owner" })).toThrow();
  });
});
