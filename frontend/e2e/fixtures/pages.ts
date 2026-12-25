import type { Page } from "@playwright/test";
import {
  API_ORIGIN,
  APP_ORIGIN,
  CONSENTS,
  CURRENT_PROGRESS,
  DASHBOARD,
  installApiFixture,
} from "./api";

// Synthetic answers for the pages that fixtures/api.ts does not serve.
// Shapes follow src/shared/api/types.ts.

const AS_OF = "2026-12-31T12:00:00+00:00";
const FINDING_ID = "00000000-0000-4000-8000-000000000001";

export const FINDING = {
  id: FINDING_ID,
  rule_id: "stale_issue",
  rule_version: 1,
  severity: "warning",
  confidence: "high",
  priority_score: 1,
  status: "open",
  title: "Four issues have had no activity for 14 days",
  description: "Open issues without a recent comment.",
  scope: "module",
  action: "Agree who picks up each stale issue.",
  falsification: "A comment was added but not synced.",
  evidence: { module: "backend/app/ingestion", pr_number: 12 },
  metrics: { n: 17, stale_issue_count: 4 },
  evidence_links: ["https://github.com/fixture/example/issues/12"],
  dedupe_key: "stale_issue:fixture",
  detected_at: AS_OF,
  resolved_at: null,
};

export const CONTRIBUTION_MAP = {
  members: [
    "an-fixture",
    "binh-fixture-with-a-long-login",
    "chi-fixture",
    "dung-fixture",
    "giang-fixture",
    "hoa-fixture",
  ].map((login, index) => ({
    login,
    prs_opened: index + 1,
    reviews: index + 2,
    issues_closed: index,
    commits: index * 7 + 3,
  })),
  commits_reliable: true,
  commits_unreliable_reasons: [],
};

const MEMBERS = CONTRIBUTION_MAP.members.map(({ login }) => login);
const MODULES = [
  "backend/app/api",
  "backend/app/ingestion",
  "backend/app/metrics",
  "frontend/src/features",
  "frontend/src/shared",
  "scripts/ci",
];

export const GRAPH = {
  nodes: [
    ...MEMBERS.map((label) => ({
      id: `member:${label}`,
      kind: "member",
      label,
    })),
    ...MODULES.map((label) => ({
      id: `module:${label}`,
      kind: "module",
      label,
    })),
  ],
  edges: MEMBERS.flatMap((login, index) => [
    {
      source: `member:${login}`,
      target: `member:${MEMBERS[(index + 1) % MEMBERS.length]}`,
      kind: "review",
      count: index + 1,
    },
    {
      source: `member:${login}`,
      target: `module:${MODULES[index]}`,
      kind: "authored_in_module",
      count: index + 2,
    },
  ]),
};

const READINESS = {
  enabled: true,
  modules: MODULES.map((module, index) => ({
    module,
    author_count: index === 0 ? 1 : 2,
    review_count: index === 0 ? 0 : 3,
    pr_count: index + 1,
    members: {},
  })),
};

const AGREEMENT = {
  id: "00000000-0000-4000-8000-000000000002",
  tenant_id: "00000000-0000-4000-8000-000000000003",
  name: "Review pull requests within 48 hours",
  metric_key: "pr_cycle_time_hours",
  comparator: "<=",
  target: 48,
  active_from: "2026-01-05",
  active_to: null,
  created_by: null,
  enforced_by: "stale_pr",
};

const INTERVENTION = {
  id: "00000000-0000-4000-8000-000000000004",
  tenant_id: AGREEMENT.tenant_id,
  finding_id: FINDING_ID,
  action: "Rotate the daily review duty",
  owner_member_id: null,
  planned_at: "2026-12-01T09:00:00+00:00",
  expected_effect: "Lower median cycle time",
  measured_at: null,
  actual_effect: null,
  notes: null,
};

const hash = (digit: string) => digit.repeat(64);

// Keys are paths below /api/v1/tenants/acme.
const ANSWERS: Record<string, unknown> = {
  "/findings": [FINDING],
  "/weekly-summary": {
    status: "template",
    provider: "template",
    text: "Weekly summary (template): 4 issues are stale. [F1]",
    citations: [{ fact_id: "F1", text: "Stale issues: 4" }],
  },
  "/agreements": [AGREEMENT],
  "/agreements/metrics": [
    {
      metric_key: "pr_cycle_time_hours",
      label: "PR cycle time",
      unit: "hours",
      default_comparator: "<=",
      default_target: 48,
      enforced_by: "stale_pr",
    },
  ],
  "/interventions": [INTERVENTION],
  "/pulse/aggregate": {
    week_start: "2026-12-28",
    respondents: 6,
    suppressed: false,
    questions: {
      satisfaction: { mean: 3.8, suppressed: false },
      learning: { mean: 4.2, suppressed: false },
      support: { mean: 3.5, suppressed: false },
    },
  },
  "/pulse/perception-gap": {
    window_start: "2026-12-10T12:00:00+00:00",
    window_end: AS_OF,
    min_n: 3,
    merged_prs: 14,
    reviews_counted: 22,
    target_source: "agreement",
    status: "measured",
    flow_score: 0.62,
    collab_score: 0.71,
    composite: 0.67,
  },
  "/contribution-map": CONTRIBUTION_MAP,
  "/collaboration-graph": GRAPH,
  "/readiness-map": READINESS,
  "/audit/verify": {
    valid: true,
    checked_entries: 2,
    checkpoint_id: "00000000-0000-4000-8000-000000000005",
    reason: "chain and checkpoint verified",
  },
  "/audit": ["consent.granted", "backfill.issues"].map((action, index) => ({
    id: `entry-${index}`,
    actor_hash: hash("a"),
    action,
    resource: "consent:pulse",
    request_hash: hash("b"),
    prev_hash: hash("c"),
    entry_hash: hash("d"),
    created_at: AS_OF,
  })),
};

const consents = {
  ...CONSENTS,
  scopes: CONSENTS.scopes.map((scope) => ({
    ...scope,
    granted: scope.scope === "pulse" || scope.scope === "contribution_map",
  })),
};

export const CORS = {
  "access-control-allow-credentials": "true",
  "access-control-allow-origin": APP_ORIGIN,
};

// The charts of the Overview and of Progress are drawn only with these.
const WEEKS = [1, 8, 15, 22].flatMap((day) =>
  ["11", "12"].map((month) => `2026-${month}-${String(day).padStart(2, "0")}`),
);
WEEKS.sort();

const ANALYTICS = {
  weeks: 8,
  window_start: `${WEEKS[0]}T12:00:00+00:00`,
  window_end: AS_OF,
  weekly: WEEKS.map((day, index) => ({
    week_start: `${day}T12:00:00+00:00`,
    week_end: `${day}T12:00:00+00:00`,
    prs_merged: index + 2,
    issues_opened: 3,
    issues_closed: (index % 3) + 1,
    first_review_median_hours: 30 - index * 2,
    first_review_n: 7,
  })),
  totals: { prs_merged: 44, issues_opened: 24, issues_closed: 15 },
  first_review_target_hours: 24,
  cycle_time: {
    n: 44,
    weak_signal: false,
    p50_hours: 15,
    p75_hours: 17,
    p90_hours: 44,
    open_n: 3,
    paired_n: 4,
    first_review_wait_p50_hours: 9,
    review_to_merge_p50_hours: 6,
  },
  pr_sizes: {
    n: 44,
    unknown_n: 1,
    threshold_lines: 400,
    buckets: [
      { key: "under_100", count: 20 },
      { key: "from_100_to_399", count: 18 },
      { key: "from_400", count: 6 },
    ],
  },
  open_age: {
    stale_after_days: 14,
    prs: { under_7: 40, from_7_to_14: 1, over_14: 0 },
    issues: { under_7: 5, from_7_to_14: 3, over_14: 2 },
  },
  findings_by_rule: [{ rule_id: "stale_issue", severity: "warning", count: 4 }],
  members: { active_n: 4, activity_consent_n: 4 },
};

const BURNUP = {
  milestone: "Sprint 1",
  due_on: "2027-01-15T12:00:00+00:00",
  time_elapsed_percent: 60,
  undated_closed_n: 0,
  points: WEEKS.map((day, index) => ({
    week_end: `${day}T12:00:00+00:00`,
    scope: 20,
    completed: index * 2,
  })),
};

/** The base fixture plus the answers above. Anything else stays unexpected. */
export async function installPagesFixture(page: Page) {
  const fixture = await installApiFixture(page, {
    consents: { body: consents },
    dashboard: { body: { ...DASHBOARD, analytics: ANALYTICS } },
    currentProgress: { body: { ...CURRENT_PROGRESS, burnup: [BURNUP] } },
  });
  // The sign-in page asks this to decide whether to offer the demo workspace.
  await page.route(`${API_ORIGIN}/api/v1/auth/mode`, (route) =>
    route.fulfill({ headers: CORS, json: { demo_mode: false } }),
  );
  const tenant = `${API_ORIGIN}/api/v1/tenants/acme`;
  await page.route(`${tenant}/**`, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(
      "/api/v1/tenants/acme",
      "",
    );
    // Any finding id shows the same finding, so /findings/<id> needs no list.
    const answer = /^\/findings\/[^/]+$/.test(path) ? FINDING : ANSWERS[path];
    if (request.method() !== "GET" || answer === undefined) {
      await route.fallback();
      return;
    }
    await route.fulfill({ headers: CORS, json: answer });
  });
  return fixture;
}
