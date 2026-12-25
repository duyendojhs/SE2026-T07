import type { Page, Route } from "@playwright/test";

// Fixed on purpose: a developer's shell must not be able to redirect the tests.
export const APP_ORIGIN = "http://127.0.0.1:4173";
export const API_ORIGIN = "http://127.0.0.1:4174";

// The sidebar asks GitHub for the picture of the signed-in person (ME_READY).
export const AVATAR_URL = "https://avatars.githubusercontent.com/u/42?s=64&v=4";
// A synthetic picture: one blue pixel.
const AVATAR_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

export const ME_READY = {
  github_id: 42,
  login: "browser-fixture",
  tenant_slug: "acme",
  role: "owner",
  member_id: "member-1",
  authorized: true,
};

const metric = (
  key: string,
  value: number | null,
  unit: string,
  n: number,
  meta?: Record<string, unknown>,
) => ({
  key,
  value,
  as_of: "2026-12-31T12:00:00+00:00",
  n,
  unit,
  weak_signal: n < 6,
  ...(meta ? { meta } : {}),
});

export const DASHBOARD = {
  as_of: "2026-12-31T12:00:00+00:00",
  kpis: {
    prs_awaiting_review: metric("prs_awaiting_review", 3, "prs", 4),
    stale_issue_count: metric("stale_issue_count", 2, "issues", 9),
    milestone_completion: metric("milestone_completion", 40, "percent", 5, {
      done: 2,
      total: 5,
      milestone: "Sprint 1",
      label: "2/5 issues",
      percent: 40,
      hidden: false,
    }),
    review_concentration_hhi: metric(
      "review_concentration_hhi",
      0.42,
      "hhi",
      9,
    ),
  },
  has_milestones: true,
  milestone_fallback: null,
  top_findings: [],
};

export const REPOSITORIES = [
  {
    id: "repo-1",
    full_name: "fixture/example",
    sync_status: "ready",
    last_synced_at: "2026-12-30T14:30:00+00:00",
  },
];

function week(
  start: string,
  end: string,
  issuesOpened: number,
  issuesClosed: number,
  prsMerged: number,
) {
  return {
    week_start: start,
    week_end: end,
    issues_opened: issuesOpened,
    issues_closed: issuesClosed,
    prs_merged: prsMerged,
  };
}

export const CURRENT_PROGRESS = {
  as_of: "2026-12-31T12:00:00+00:00",
  weeks: 4,
  series: [
    week("2026-12-03T12:00:00+00:00", "2026-12-10T12:00:00+00:00", 0, 4, 2),
    week("2026-12-10T12:00:00+00:00", "2026-12-17T12:00:00+00:00", 1, 2, 3),
    week("2026-12-17T12:00:00+00:00", "2026-12-24T12:00:00+00:00", 2, 1, 4),
    week("2026-12-24T12:00:00+00:00", "2026-12-31T12:00:00+00:00", 3, 5, 6),
  ],
  milestones: [
    metric("milestone_completion", 50, "percent", 8, {
      done: 4,
      total: 8,
      milestone: "Sprint 1",
      label: "4/8 issues",
      percent: 50,
      hidden: false,
    }),
  ],
  has_milestones: true,
  scope_change: metric("scope_change", 8, "issues", 8, {
    window_days: 7,
    status: "known",
  }),
  throughput_fallback: null,
};

export const HISTORICAL_PROGRESS = {
  as_of: "2026-12-03T12:00:00+00:00",
  weeks: 4,
  series: [
    week("2026-11-05T12:00:00+00:00", "2026-11-12T12:00:00+00:00", 1, 2, 3),
    week("2026-11-12T12:00:00+00:00", "2026-11-19T12:00:00+00:00", 2, 3, 4),
    week("2026-11-19T12:00:00+00:00", "2026-11-26T12:00:00+00:00", 0, 1, 1),
    week("2026-11-26T12:00:00+00:00", "2026-12-03T12:00:00+00:00", 4, 0, 2),
  ],
  milestones: [],
  has_milestones: false,
  scope_change: metric("scope_change", null, "issues", 0, {
    window_days: 7,
    status: "unknown",
  }),
  throughput_fallback: {
    metric: metric("throughput_per_week", 1, "prs/week", 1),
    reason: "No milestones found; showing weekly throughput instead.",
  },
};

export const CONSENTS = {
  version: 1,
  scopes: [
    {
      scope: "ingestion",
      alias: "a",
      version: 1,
      granted: false,
      granted_at: null,
      withdrawn_at: null,
    },
    {
      scope: "contribution_map",
      alias: "b",
      version: 1,
      granted: true,
      granted_at: "2026-12-10T10:00:00+00:00",
      withdrawn_at: null,
    },
    {
      scope: "ai_signal",
      alias: "c",
      version: 1,
      granted: false,
      granted_at: null,
      withdrawn_at: null,
    },
    {
      scope: "pulse",
      alias: "d",
      version: 1,
      granted: false,
      granted_at: null,
      withdrawn_at: null,
    },
  ],
};

interface ResponseSpec {
  status?: number;
  body: unknown;
}

export interface FixtureOptions {
  me?: typeof ME_READY;
  dashboard?: ResponseSpec;
  repositories?: ResponseSpec;
  currentProgress?: ResponseSpec;
  historicalProgress?: ResponseSpec;
  consents?: ResponseSpec;
  sync?: ResponseSpec;
}

const jsonHeaders = {
  "access-control-allow-credentials": "true",
  "access-control-allow-headers": "Accept, Content-Type",
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-origin": APP_ORIGIN,
  "content-type": "application/json",
};

function response(body: unknown, status = 200): ResponseSpec {
  return { body, status };
}

export async function installApiFixture(
  page: Page,
  options: FixtureOptions = {},
): Promise<{ unexpectedRequests: string[] }> {
  const unexpectedRequests: string[] = [];
  const fixture = {
    me: options.me ?? ME_READY,
    dashboard: options.dashboard ?? response(DASHBOARD),
    repositories: options.repositories ?? response(REPOSITORIES),
    currentProgress: options.currentProgress ?? response(CURRENT_PROGRESS),
    historicalProgress:
      options.historicalProgress ?? response(HISTORICAL_PROGRESS),
    consents: options.consents ?? response(CONSENTS),
  };

  const fulfill = async (route: Route, spec: ResponseSpec) => {
    await route.fulfill({
      status: spec.status ?? 200,
      headers: jsonHeaders,
      body: JSON.stringify(spec.body),
    });
  };

  await page.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin === API_ORIGIN) {
      if (
        options.sync &&
        request.method() === "POST" &&
        /^\/api\/v1\/tenants\/acme\/repos\/[^/]+\/sync$/.test(url.pathname)
      ) {
        await fulfill(route, options.sync);
        return;
      }
      if (request.method() === "GET") {
        if (url.pathname === "/api/v1/me") {
          await fulfill(route, response(fixture.me));
          return;
        }
        if (url.pathname === "/api/v1/tenants/acme/dashboard") {
          await fulfill(route, fixture.dashboard);
          return;
        }
        if (url.pathname === "/api/v1/tenants/acme/repos") {
          await fulfill(route, fixture.repositories);
          return;
        }
        if (url.pathname === "/api/v1/tenants/acme/progress") {
          await fulfill(
            route,
            url.searchParams.has("as_of")
              ? fixture.historicalProgress
              : fixture.currentProgress,
          );
          return;
        }
        if (url.pathname === "/api/v1/tenants/acme/me/consents") {
          await fulfill(route, fixture.consents);
          return;
        }
      }
      unexpectedRequests.push(
        `${request.method()} ${url.pathname}${url.search}`,
      );
      await route.abort();
      return;
    }
    if (request.url() === AVATAR_URL) {
      await route.fulfill({ contentType: "image/png", body: AVATAR_PNG });
      return;
    }
    if (url.origin === APP_ORIGIN) {
      await route.continue();
      return;
    }
    unexpectedRequests.push(`${request.method()} ${url.toString()}`);
    await route.abort();
  });

  return { unexpectedRequests };
}
