import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import PrivacyPage from "@/app/(workspace)/privacy/page";
import { CoachingView } from "@/features/coaching/CoachingView";
import { ConsentsView } from "@/features/consents/ConsentsView";
import { DashboardView } from "@/features/dashboard/DashboardView";
import { FindingDetailView } from "@/features/finding-detail/FindingDetailView";
import { FindingsListView } from "@/features/findings/FindingsListView";
import { PulseView } from "@/features/pulse/PulseView";
import { TransparencyView } from "@/features/transparency/TransparencyView";
import { WeeklySummaryView } from "@/features/weekly-summary/WeeklySummaryView";
import { ME_READY, stubApi } from "./mockApi";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

afterEach(() => vi.unstubAllGlobals());

// A field or rule name, a version tag, a hash algorithm or a decision number.
const INTERNAL = /[A-Za-z]+_[A-Za-z_]+|@v\d+|HMAC|SHA-?256|ADR[- ]?\d+/g;

/** Everything a person can read or a screen reader can announce. */
function internalNames(root: HTMLElement = document.body): string[] {
  const texts = [root.textContent ?? ""];
  for (const element of root.querySelectorAll("*")) {
    for (const name of ["aria-label", "title", "alt", "placeholder"]) {
      texts.push(element.getAttribute(name) ?? "");
    }
  }
  return texts.join("\n").match(INTERNAL) ?? [];
}

// The shipped rules (backend/app/rules/definitions) and what each one reports.
const RULES: Array<[string, Record<string, number>]> = [
  ["module_coverage_risk", { module_author_count: 1, module_review_count: 0 }],
  ["review_concentration", { review_concentration_hhi: 0.62 }],
  ["review_latency", { review_latency_hours: 52.5 }],
  [
    "review_too_fast",
    {
      pr_changed_lines: 640,
      first_approval_minutes: 2,
      review_comment_count: 0,
    },
  ],
  ["stale_issue", { stale_issue_count: 4 }],
  ["stale_pr", { stale_pr_count: 2 }],
  ["wip_limit", { wip_count: 7 }],
];

function finding(rule: string, metrics: Record<string, number>) {
  return {
    id: rule.replace(/_/g, "-"),
    rule_id: rule,
    rule_version: 1,
    severity: "warning",
    confidence: "medium",
    priority_score: 60,
    status: "open",
    title: "Synthetic finding",
    description: "Do the next step.",
    scope: rule === "module_coverage_risk" ? "module" : "team",
    action: "Do the next step.",
    // As the backend sends it: the definition's own wording, names included.
    falsification: `${rule} is 0 at the same as_of. HHI below the line.`,
    evidence: { threshold_source: "default" },
    metrics: { ...metrics, n: 8, weak_signal: false },
    evidence_links: [],
    dedupe_key: `${rule}@v1:team`,
    detected_at: "2026-12-10T11:00:00+00:00",
    resolved_at: null,
  };
}

const FINDINGS = RULES.map(([rule, metrics]) => finding(rule, metrics));
const ME = { "GET /api/v1/me": () => ({ body: ME_READY }) };
const BASE = "/api/v1/tenants/acme";

function get(body: unknown) {
  return () => ({ body });
}

function kpi(key: string, unit: string, value: number) {
  return { key, unit, value, n: 8, as_of: "2026-12-10T12:00:00+00:00" };
}

describe("pages show plain names, not internal identifiers", () => {
  it("Overview", async () => {
    stubApi({
      ...ME,
      [`GET ${BASE}/dashboard`]: get({
        as_of: "2026-12-10T12:00:00+00:00",
        kpis: {
          prs_awaiting_review: kpi("prs_awaiting_review", "count", 3),
          stale_issue_count: kpi("stale_issue_count", "count", 2),
          milestone_completion: kpi("milestone_completion", "percent", 40),
          review_concentration_hhi: kpi(
            "review_concentration_hhi",
            "index",
            0.4,
          ),
        },
        has_milestones: true,
        milestone_fallback: null,
        top_findings: FINDINGS.slice(0, 3),
      }),
      [`GET ${BASE}/repos`]: get([
        {
          id: "r1",
          full_name: "org/alpha",
          sync_status: "ready",
          last_synced_at: null,
        },
      ]),
    });
    render(<DashboardView />);
    await screen.findByRole("heading", { name: "Recommended actions" });
    // The header names the repository too.
    await screen.findAllByText("org/alpha");

    expect(internalNames()).toEqual([]);
  });

  it("Findings", async () => {
    stubApi({ ...ME, [`GET ${BASE}/findings`]: get(FINDINGS) });
    render(<FindingsListView />);
    await screen.findByText("7 findings.");

    expect(internalNames()).toEqual([]);
  });

  it.each(FINDINGS)("Finding detail: $rule_id", async (item) => {
    stubApi({ ...ME, [`GET ${BASE}/findings/${item.id}`]: get(item) });
    render(<FindingDetailView findingId={item.id} />);
    await screen.findByRole("heading", { name: "Synthetic finding" });

    expect(internalNames()).toEqual([]);
  });

  it("Coaching", async () => {
    stubApi({
      ...ME,
      [`GET ${BASE}/agreements/metrics`]: get([]),
      [`GET ${BASE}/agreements`]: get(
        ["wip_count", "review_latency_hours", "my_own_metric"].map(
          (metric_key, index) => ({
            id: `a${index}`,
            name: `Agreement ${index}`,
            metric_key,
            comparator: "<=",
            target: 5,
            active_from: "2026-12-01",
            active_to: null,
            enforced_by: null,
          }),
        ),
      ),
      [`GET ${BASE}/interventions`]: get([]),
    });
    render(<CoachingView />);
    await screen.findByText("Agreement 2");
    await screen.findByText("No interventions recorded yet.");

    expect(internalNames()).toEqual([]);
  });

  it("Consents", async () => {
    stubApi({
      ...ME,
      [`GET ${BASE}/me/consents`]: get({
        version: 1,
        scopes: [
          "ingestion",
          "contribution_map",
          "ai_signal",
          "pulse",
          "a_new_scope",
        ].map((scope) => ({ scope, granted: true })),
      }),
    });
    render(<ConsentsView />);
    await screen.findByRole("heading", { name: "My consents" });

    expect(internalNames()).toEqual([]);
  });

  it("Transparency", async () => {
    const entries = [
      ["installation.denied", "installation:12"],
      ["installation.connected", "installation:12"],
      ["agreement.created", "agreement:review_latency_hours"],
      ["intervention.created", "intervention:0f1e"],
      ["consent.granted", "consent:contribution_map"],
      ["consent.withdrawn", "consent:ai_signal"],
      ["consent.purge_reconciled", "consent:0f1e"],
      ["finding.acknowledged", "finding:stale_issue@v1"],
      ["pulse.submitted", "pulse:2026-12-21"],
      ["issue.title.undo", "repos/1/issues/2/title"],
      ["github.webhook", "pull_request_review"],
      ["github.backfill", "org/alpha/pull_requests"],
      ["demo.seeded", "tenant:acme"],
      ["member.personal_data_purged", "member:0f1e"],
      ["retention.run", "retention"],
      ["rules.evaluated", "tenant:acme"],
      ["a.new_action", "a_new:resource"],
    ];
    stubApi({
      ...ME,
      [`GET ${BASE}/audit/verify`]: get({
        valid: false,
        checked_entries: 3,
        checkpoint_id: "c-1",
        reason: "prev_hash mismatch",
      }),
      [`GET ${BASE}/audit`]: get(
        entries.map(([action, resource], index) => ({
          id: `e${index}`,
          actor_hash: "0123456789abcdef0123",
          action,
          resource,
          created_at: "2026-12-10T12:00:00+00:00",
        })),
      ),
    });
    render(<TransparencyView />);
    await screen.findByRole("table");
    await screen.findByTestId("audit-verdict");

    // The one place that may quote the server: opened on request.
    screen.getByText("Technical details").closest("details")!.remove();
    expect(internalNames()).toEqual([]);
  });

  // Only the plain words the page adds. The summary and fact sentences are
  // written by the backend and are a separate change.
  it("Weekly summary", async () => {
    stubApi({
      ...ME,
      [`GET ${BASE}/weekly-summary`]: get({
        status: "llm",
        text: "Reviews were steady [F1].",
        provider: "open_router",
        citations: [{ fact_id: "F1", text: "Reviews were steady." }],
      }),
    });
    render(<WeeklySummaryView />);
    await screen.findByTestId("citations-list");

    expect(internalNames()).toEqual([]);
    expect(document.body).not.toHaveTextContent(/provider|LLM/i);
  });

  it("Pulse asks for the consent by the name Consents shows", async () => {
    stubApi({
      ...ME,
      [`GET ${BASE}/me/consents`]: get({
        version: 1,
        scopes: [{ scope: "pulse", granted: false }],
      }),
    });
    render(<PulseView />);

    expect(await screen.findByRole("note")).toHaveTextContent(
      "Grant “Weekly pulse” in consent settings",
    );
  });

  it("Privacy, outside the published policy", () => {
    render(<PrivacyPage />);
    screen.getByRole("article", { name: "Privacy statement" }).remove();

    expect(internalNames()).toEqual([]);
    expect(document.body).not.toHaveTextContent("PRIVACY.md");
  });
});
