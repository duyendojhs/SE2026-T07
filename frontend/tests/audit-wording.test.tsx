import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CoachingView } from "@/features/coaching/CoachingView";
import { ContributionMapView } from "@/features/contribution-map/ContributionMapView";
import { DashboardView } from "@/features/dashboard/DashboardView";
import { FindingDetailView } from "@/features/finding-detail/FindingDetailView";
import { FindingsListView } from "@/features/findings/FindingsListView";
import { customMetricName } from "@/shared/lib/labels";
import { ME_READY, stubApi } from "./mockApi";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

const BASE = "/api/v1/tenants/acme";
const ME = { "GET /api/v1/me": () => ({ body: ME_READY }) };
const get = (body: unknown) => () => ({ body });

const FINDING = {
  id: "f-1",
  rule_id: "wip_limit",
  rule_version: 1,
  severity: "warning",
  confidence: "medium",
  priority_score: 60,
  status: "resolved",
  title: "Synthetic finding",
  description: "Text.",
  scope: "team",
  action: "Do the next step.",
  falsification: "Fewer open pull requests.",
  evidence: {},
  metrics: { wip_count: 7, n: 8 },
  evidence_links: [
    "https://github.com/org/alpha/pull/1",
    "javascript:alert(1)",
  ],
  dedupe_key: "wip_limit@v1:team",
  detected_at: "2026-12-10T11:00:00+00:00",
  resolved_at: "2026-12-10T23:30:00+00:00" as string | null,
};

const kpi = (key: string, value: number | null) => ({
  key,
  value,
  unit: "count",
  n: 9,
  as_of: "2026-12-10T12:00:00+00:00",
});

async function overview(analytics: Record<string, unknown> | undefined) {
  stubApi({
    ...ME,
    [`GET ${BASE}/dashboard`]: get({
      as_of: "2026-12-10T12:00:00+00:00",
      kpis: {
        prs_awaiting_review: kpi("prs_awaiting_review", 0),
        stale_issue_count: kpi("stale_issue_count", 0),
        milestone_completion: kpi("milestone_completion", 40),
        review_concentration_hhi: kpi("review_concentration_hhi", null),
      },
      has_milestones: true,
      milestone_fallback: null,
      top_findings: [],
      analytics,
    }),
    [`GET ${BASE}/repos`]: get([]),
  });
  render(<DashboardView />);
  await screen.findByTestId("kpi-review_concentration_hhi");
}

describe("Overview", () => {
  it("says there are no reviews yet instead of missing data", async () => {
    await overview(undefined);
    expect(
      screen.getByTestId("kpi-review_concentration_hhi"),
    ).toHaveTextContent("No reviews yet");
  });

  it("does not say everyone shares when there is nobody", async () => {
    await overview({
      weeks: 8,
      window_start: "",
      window_end: "",
      weekly: [],
      totals: { prs_merged: 0, issues_opened: 0, issues_closed: 0 },
      findings_by_rule: [],
      members: { active_n: 0, activity_consent_n: 0 },
    });
    expect(document.body).not.toHaveTextContent("All members share");
  });
});

describe("Finding detail", () => {
  async function detail(extra: Partial<typeof FINDING> = {}) {
    stubApi({
      ...ME,
      [`GET ${BASE}/findings/f-1`]: get({ ...FINDING, ...extra }),
    });
    render(<FindingDetailView findingId="f-1" />);
    await screen.findByRole("heading", { name: "Synthetic finding" });
  }

  it("gives the resolved day in UTC", async () => {
    await detail();
    expect(document.body).toHaveTextContent("resolved on Dec 10, 2026.");
  });

  it("stays usable with a resolved time that is no date", async () => {
    await detail({ resolved_at: "soon" });
    expect(document.body).toHaveTextContent("This finding is resolved.");
  });

  it("links only web addresses", async () => {
    await detail();
    expect(screen.getByRole("link", { name: /pull\/1/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /javascript/ })).toBeNull();
    expect(screen.getByText("javascript:alert(1)")).toBeInTheDocument();
  });

  it("has a way back above the finding and one name for the action", async () => {
    await detail({ status: "open", resolved_at: null });
    expect(screen.getByRole("link", { name: "← Findings" })).toHaveAttribute(
      "href",
      "/findings",
    );
    expect(
      screen.getByRole("link", { name: "Plan intervention" }),
    ).toBeInTheDocument();
  });
});

describe("Findings filters", () => {
  it("shows a chip for each filter and returns focus to the first one", async () => {
    window.history.replaceState(
      null,
      "",
      "/findings?severity=warning&status=open",
    );
    stubApi({ ...ME, [`GET ${BASE}/findings`]: get([]) });
    const user = userEvent.setup();
    render(<FindingsListView />);
    expect(
      await screen.findByRole("button", { name: "Remove filter: Warning" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Remove filter: Open" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByRole("combobox", { name: "Kind" })).toHaveFocus();
  });
});

describe("Coaching", () => {
  it("names a metric the same when the metric list fails", () => {
    expect(customMetricName("review_latency_hours")).toBe(
      "Median review latency",
    );
    expect(customMetricName("target_cycle_hours")).toBe("Target PR cycle time");
    expect(customMetricName("wip_count")).toBe("Open non-draft PR limit (WIP)");
    expect(customMetricName("review_concentration_hhi")).toBe(
      "Review concentration (HHI)",
    );
  });

  it("says at the field that a five-digit year is not a time", async () => {
    let posted = false;
    stubApi({
      ...ME,
      [`GET ${BASE}/agreements/metrics`]: get([]),
      [`GET ${BASE}/agreements`]: get([]),
      [`GET ${BASE}/interventions`]: get([]),
      [`POST ${BASE}/interventions`]: () => {
        posted = true;
        return { body: {} };
      },
    });
    const user = userEvent.setup();
    render(<CoachingView />);
    await user.click(
      await screen.findByRole("button", { name: "New intervention" }),
    );
    await user.type(await screen.findByLabelText("Action"), "Review daily");
    const planned = screen.getByLabelText("Planned at (optional)");
    fireEvent.change(planned, { target: { value: "20260-01-01T10:00" } });
    await user.click(
      screen.getByRole("button", { name: "Record intervention" }),
    );
    expect(planned).toHaveAccessibleDescription(
      "Enter a date with a four-digit year.",
    );
    expect(planned).toHaveFocus();
    expect(posted).toBe(false);
  });
});

describe("Contribution map", () => {
  it("opens consent settings without a full reload link style", async () => {
    stubApi({
      ...ME,
      [`GET ${BASE}/contribution-map`]: get({
        members: [],
        commits_reliable: true,
        commits_unreliable_reasons: [],
      }),
    });
    render(<ContributionMapView />);
    expect(
      await screen.findByRole("link", { name: "Open consent settings" }),
    ).toHaveClass("min-h-6", "text-[var(--primary)]");
  });
});
