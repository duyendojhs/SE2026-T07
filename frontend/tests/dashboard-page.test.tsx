import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import HomePage from "@/app/(workspace)/page";
import { ME_READY, stubApi } from "./mockApi";

// The first choice of consents has its own tests; here only the dashboard asks.
vi.mock("@/features/consents/ConsentOnboarding", () => ({
  ConsentOnboarding: () => null,
}));

/** The repository card; the header names the repository too. */
const repositoryCard = () =>
  within(
    screen
      .getByRole("heading", { name: "Repository sync status" })
      .closest("section")!,
  );

afterEach(() => vi.unstubAllGlobals());

function kpi(
  key: string,
  value: number | null,
  unit: string,
  n: number,
  extra: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    key,
    value,
    as_of: "2026-12-10T12:00:00+00:00",
    n,
    unit,
    weak_signal: n < 6,
    ...extra,
  };
}

interface DashboardShape {
  as_of: string;
  kpis: Record<string, Record<string, unknown>>;
  has_milestones: boolean;
  milestone_fallback: Record<string, unknown> | null;
  top_findings: Array<Record<string, unknown>>;
  [key: string]: unknown;
}

function dashboardPayload(
  overrides: Record<string, unknown> = {},
): DashboardShape {
  return {
    as_of: "2026-12-10T12:00:00+00:00",
    kpis: {
      prs_awaiting_review: kpi("prs_awaiting_review", 3, "prs", 4),
      stale_issue_count: kpi("stale_issue_count", 2, "issues", 9),
      milestone_completion: kpi("milestone_completion", 40.0, "percent", 5, {
        meta: {
          done: 2,
          total: 5,
          milestone: "Sprint 1",
          label: "2/5 issues",
          percent: 40.0,
          hidden: false,
        },
      }),
      review_concentration_hhi: kpi("review_concentration_hhi", 0.42, "hhi", 9),
    },
    has_milestones: true,
    milestone_fallback: null,
    top_findings: [
      {
        id: "finding-1",
        rule_id: "stale_pr",
        rule_version: 1,
        severity: "warning",
        confidence: "medium",
        priority_score: 90,
        status: "open",
        title: "Stale open pull requests",
        description: "Two PRs are waiting.",
        scope: "team",
        action: "Review the oldest PR.",
        falsification: "If both PRs merge today.",
        evidence: {},
        metrics: { n: 4, weak_signal: true },
        evidence_links: [],
        dedupe_key: "stale_pr@v1:team:open",
        detected_at: "2026-12-10T11:00:00+00:00",
        resolved_at: null,
      },
    ],
    ...overrides,
  } as DashboardShape;
}

const repositories = [
  {
    id: "repo-1",
    full_name: "org/alpha",
    sync_status: "ready",
    last_synced_at: "2026-12-11T14:30:00+00:00",
  },
  {
    id: "repo-2",
    full_name: "org/beta",
    sync_status: "pending",
    last_synced_at: null,
  },
];

describe("overview dashboard", () => {
  it("shows four KPIs with sample sizes, weak-signal badges, milestone counts and top findings", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({
        body: dashboardPayload(),
      }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: repositories }),
    });
    render(<HomePage />);

    await waitFor(() =>
      expect(screen.getByTestId("kpi-prs_awaiting_review")).toHaveTextContent(
        "3",
      ),
    );
    expect(screen.getByText("PRs awaiting review")).toBeVisible();
    expect(screen.getByText("Stale issues")).toBeVisible();
    expect(screen.getByText("Review concentration (HHI)")).toBeVisible();
    expect(
      screen.getByTestId("kpi-prs_awaiting_review").parentElement,
    ).toHaveTextContent("Weak signal");
    expect(
      screen.getByTestId("kpi-prs_awaiting_review").parentElement,
    ).toHaveTextContent("Based on 4 pull requests on record");
    expect(
      screen.getByTestId("kpi-stale_issue_count").parentElement,
    ).not.toHaveTextContent("Weak signal");
    expect(screen.getByTestId("kpi-milestone_completion")).toHaveTextContent(
      "40.0%",
    );
    expect(screen.getByText("2/5 issues")).toBeVisible();
    const recommendations = screen
      .getByRole("heading", { name: "Recommended actions" })
      .closest("section")!;
    const row = within(recommendations).getByRole("listitem");
    const link = within(row).getByRole("link", {
      name: /^Review the oldest PR/,
    });
    expect(link).toHaveAttribute("href", "/findings/finding-1");
    expect(
      within(row).getByRole("link", { name: /^Plan intervention/ }),
    ).toHaveAttribute("href", "/coaching?finding=finding-1");
    expect(within(link).getByText("Review the oldest PR.")).toBeVisible();
    expect(within(link).getByText("Stale open pull requests")).toBeVisible();
    await waitFor(() =>
      expect(repositoryCard().getByText("org/alpha")).toBeVisible(),
    );
    expect(repositoryCard().getByText("org/beta")).toBeVisible();
    expect(screen.getByText("Status: Synced")).toBeVisible();
    expect(screen.getByText("Status: Not synced yet")).toBeVisible();
    expect(screen.getByText(/Dec 11, 2026.*UTC/)).toBeVisible();
    expect(screen.getByText("Last synced: No recorded sync")).toBeVisible();
  });

  it("hides empty milestones and explains the throughput fallback", async () => {
    const payload = dashboardPayload({ has_milestones: false });
    payload.kpis.milestone_completion = kpi(
      "milestone_completion",
      null,
      "percent",
      0,
      {
        meta: {
          done: 0,
          total: 0,
          milestone: null,
          label: "0/0 issues",
          percent: null,
          hidden: true,
        },
      },
    );
    payload.milestone_fallback = {
      metric: kpi("throughput_per_week", 2, "prs/week", 8),
      reason: "No milestones found; showing weekly throughput instead.",
    };
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({ body: payload }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: repositories }),
    });
    render(<HomePage />);

    await waitFor(() =>
      expect(screen.getByText("No milestones found")).toBeVisible(),
    );
    expect(
      screen.getByText(
        "No milestones found; showing weekly throughput instead.",
      ),
    ).toBeVisible();
    expect(screen.queryByText("0/0 issues")).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("kpi-milestone_completion"),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/Throughput:/)).toBeVisible();
  });

  it("shows an empty repository list without hiding dashboard KPIs", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({
        body: dashboardPayload(),
      }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: [] }),
    });
    render(<HomePage />);
    expect(await screen.findByText("No repositories connected.")).toBeVisible();
    expect(screen.getByTestId("kpi-prs_awaiting_review")).toHaveTextContent(
      "3",
    );
  });

  it("retries only the failed repository request while keeping KPIs", async () => {
    let attempts = 0;
    const fetchMock = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({
        body: dashboardPayload(),
      }),
      "GET /api/v1/tenants/acme/repos": () =>
        ++attempts === 1
          ? { status: 503, body: { detail: "Sync unavailable" } }
          : { body: repositories },
    });
    render(<HomePage />);
    expect(
      await screen.findByText(
        "The server had a problem. Try again in a moment.",
      ),
    ).toBeVisible();
    expect(screen.getByTestId("kpi-prs_awaiting_review")).toHaveTextContent(
      "3",
    );
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Retry repository sync" }));
    await waitFor(() =>
      expect(repositoryCard().getByText("org/alpha")).toBeVisible(),
    );
    const paths = fetchMock.mock.calls.map(
      ([input]) => new URL(String(input)).pathname,
    );
    expect(paths.filter((path) => path.endsWith("/dashboard"))).toHaveLength(1);
    expect(paths.filter((path) => path.endsWith("/repos"))).toHaveLength(2);
  });

  it("shows dashboard loading before its request completes", async () => {
    let finish: (response: Response) => void = () => {};
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const path = new URL(String(input)).pathname;
        if (path === "/api/v1/me")
          return Promise.resolve(Response.json(ME_READY));
        if (path.endsWith("/dashboard"))
          return new Promise<Response>((resolve) => {
            finish = resolve;
          });
        if (path.endsWith("/repos")) return Promise.resolve(Response.json([]));
        throw new Error(`Unexpected request: ${path}`);
      }),
    );
    render(<HomePage />);
    expect(await screen.findByText("Loading dashboard…")).toBeVisible();
    await act(async () => finish(Response.json(dashboardPayload())));
    expect(
      await screen.findByTestId("kpi-prs_awaiting_review"),
    ).toHaveTextContent("3");
  });

  it("retries a failed dashboard request", async () => {
    let attempts = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () =>
        ++attempts === 1
          ? { status: 503, body: { detail: "Dashboard unavailable" } }
          : { body: dashboardPayload() },
      "GET /api/v1/tenants/acme/repos": () => ({ body: [] }),
    });
    render(<HomePage />);
    expect(
      await screen.findByText(
        "The server had a problem. Try again in a moment.",
      ),
    ).toBeVisible();
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Retry" }));
    expect(
      await screen.findByTestId("kpi-prs_awaiting_review"),
    ).toHaveTextContent("3");
    expect(attempts).toBe(2);
  });

  it("shows unavailable KPI values, keeps valid zeroes, and limits linked findings to three", async () => {
    const payload = dashboardPayload();
    payload.kpis.prs_awaiting_review = kpi(
      "prs_awaiting_review",
      null,
      "prs",
      0,
    );
    payload.kpis.stale_issue_count = kpi("stale_issue_count", 0, "issues", 8);
    payload.top_findings = [1, 2, 3, 4].map((number) => ({
      ...payload.top_findings[0],
      id: `finding-${number}`,
      title: `Finding ${number}`,
      action: `Action ${number}`,
    }));
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({ body: payload }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: [] }),
    });
    render(<HomePage />);
    expect(
      await screen.findByTestId("kpi-prs_awaiting_review"),
    ).toHaveTextContent("Data unavailable");
    expect(screen.getByTestId("kpi-stale_issue_count")).toHaveTextContent("0");
    const recommendations = screen
      .getByRole("heading", { name: "Recommended actions" })
      .closest("section")!;
    const rows = within(recommendations).getAllByRole("listitem");
    expect(rows).toHaveLength(3);
    for (const [index, row] of rows.entries()) {
      const number = index + 1;
      const link = within(row).getByRole("link", { name: /^Action/ });
      expect(link).toHaveAttribute("href", `/findings/finding-${number}`);
      expect(within(link).getByText(`Action ${number}`)).toBeVisible();
      expect(within(link).getByText(`Finding ${number}`)).toBeVisible();
    }
    expect(
      within(recommendations).queryByText("Finding 4"),
    ).not.toBeInTheDocument();
    expect(
      within(recommendations).queryByText("Action 4"),
    ).not.toBeInTheDocument();
  });

  it.each([null, "", "   ", undefined])(
    "keeps the finding link when action is %s",
    async (action) => {
      const payload = dashboardPayload();
      payload.top_findings[0].action = action;
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/dashboard": () => ({ body: payload }),
        "GET /api/v1/tenants/acme/repos": () => ({ body: [] }),
      });
      render(<HomePage />);

      const recommendations = await screen.findByRole("heading", {
        name: "Recommended actions",
      });
      const row = within(recommendations.closest("section")!).getByRole(
        "listitem",
      );
      const link = within(row).getByRole("link", {
        name: /^Stale open pull requests/,
      });
      expect(link).toHaveAttribute("href", "/findings/finding-1");
      expect(
        within(row).getByText("No recommended action available."),
      ).toBeVisible();
      expect(link).not.toHaveTextContent("No recommended action available.");
      expect(row).not.toHaveTextContent("Two PRs are waiting.");
    },
  );

  it("asks unauthenticated users to sign in instead of calling tenant APIs", async () => {
    const fetchMock = stubApi({
      "GET /api/v1/me": () => ({
        status: 401,
        body: { detail: "not authenticated" },
      }),
    });
    render(<HomePage />);
    await waitFor(() =>
      expect(screen.getByText("Sign in required")).toBeVisible(),
    );
    expect(
      screen.getByRole("link", { name: "Sign in with GitHub" }),
    ).toHaveAttribute(
      "href",
      expect.stringMatching(/\/api\/v1\/auth\/github\/login$/),
    );
    const calledPaths = fetchMock.mock.calls.map(([input]) => String(input));
    expect(calledPaths.some((path) => path.includes("/tenants/"))).toBe(false);
  });

  it("announces dashboard error, keeps Retry focus on failure/recovery, and prevents long-token overflow", async () => {
    let dashAttempts = 0;
    let repoAttempts = 0;
    const longReason = "milestone_fallback_" + "unbreakable_".repeat(8);
    const longRule = "R1_" + "VERY_LONG_RULE_ID_".repeat(6);
    const longStatus = "syncing_" + "long_status_token_".repeat(5);
    const payload = dashboardPayload({
      has_milestones: false,
      milestone_fallback: {
        metric: kpi("throughput_per_week", 2, "prs/week", 8),
        reason: longReason,
      },
    });
    payload.top_findings[0].rule_id = longRule;

    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => {
        dashAttempts += 1;
        return dashAttempts <= 2
          ? { status: 500, body: { detail: "Dashboard down" } }
          : { body: payload };
      },
      "GET /api/v1/tenants/acme/repos": () => {
        repoAttempts += 1;
        return repoAttempts <= 2
          ? { status: 500, body: { detail: "Repos down" } }
          : {
              body: [
                {
                  ...repositories[0],
                  sync_status: longStatus,
                },
              ],
            };
      },
    });
    const user = userEvent.setup();
    render(<HomePage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The server had a problem. Try again in a moment.",
    );
    const dashRetry = screen.getByRole("button", { name: "Retry" });
    expect(dashRetry).toHaveClass("border-[var(--control-border)]");
    dashRetry.focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("button", { name: "Retry" })).toHaveFocus();

    await user.keyboard("{Enter}");
    const kpiValue = await screen.findByTestId("kpi-prs_awaiting_review");
    expect(kpiValue.closest("div[tabindex='-1']")).toHaveFocus();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /The server had a problem/,
    );
    const syncRetry = screen.getByRole("button", {
      name: "Retry repository sync",
    });
    expect(syncRetry).toHaveClass("border-[var(--control-border)]");
    syncRetry.focus();
    await user.keyboard("{Enter}");
    expect(
      await screen.findByRole("button", { name: "Retry repository sync" }),
    ).toHaveFocus();

    await user.keyboard("{Enter}");
    await waitFor(() => repositoryCard().getByText("org/alpha"));
    expect(
      screen.getByRole("heading", { name: "Repository sync status" }),
    ).toHaveFocus();
    expect(screen.getByText(longReason)).toHaveClass(
      "break-words",
      "[overflow-wrap:anywhere]",
    );
    expect(screen.getByText(/Other finding type/)).toHaveClass(
      "break-words",
      "[overflow-wrap:anywhere]",
    );
    expect(screen.getByText("Status: Unknown")).toHaveClass(
      "break-words",
      "[overflow-wrap:anywhere]",
    );
  });

  it("syncs a repository on Sync now click, displays counts and backfill_days, and reloads dashboard", async () => {
    let dashboardCalls = 0;
    const fetchMock = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => {
        dashboardCalls += 1;
        return { body: dashboardPayload() };
      },
      "GET /api/v1/tenants/acme/repos": () => ({ body: [repositories[0]] }),
      "POST /api/v1/tenants/acme/repos/repo-1/sync": () => ({
        body: {
          status: "ready",
          counts: { issues: 5, prs: 3 },
          errors: [],
          backfill_days: 90,
        },
      }),
    });
    const user = userEvent.setup();
    render(<HomePage />);

    const syncBtn = await screen.findByRole("button", { name: "Sync now" });
    await user.click(syncBtn);

    expect(
      await screen.findByText(/Synced \(90-day backfill\): 5 issues, 3 prs\./),
    ).toBeVisible();
    await waitFor(() => expect(dashboardCalls).toBe(2));
    const syncCall = fetchMock.mock.calls.find(([input]) =>
      String(input).endsWith("/repos/repo-1/sync"),
    );
    expect(syncCall?.[1]).toMatchObject({
      method: "POST",
      credentials: "include",
    });
  });

  it("shows cooldown Retry-After message on 429 and hides Sync now for viewer", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({
        body: dashboardPayload(),
      }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: [repositories[0]] }),
      "POST /api/v1/tenants/acme/repos/repo-1/sync": () => ({
        status: 429,
        headers: { "Retry-After": "42" },
        body: { detail: "sync cooldown active" },
      }),
    });
    const user = userEvent.setup();
    const { unmount } = render(<HomePage />);

    await user.click(await screen.findByRole("button", { name: "Sync now" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Sync cooldown active. Try again in 42s.",
    );
    unmount();

    stubApi({
      "GET /api/v1/me": () => ({ body: { ...ME_READY, role: "viewer" } }),
      "GET /api/v1/tenants/acme/dashboard": () => ({
        body: dashboardPayload(),
      }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: [repositories[0]] }),
    });
    render(<HomePage />);
    await waitFor(() =>
      expect(repositoryCard().getByText("org/alpha")).toBeVisible(),
    );
    expect(
      screen.queryByRole("button", { name: "Sync now" }),
    ).not.toBeInTheDocument();
  });

  it("shows clear inline messages for 409 and 503 sync errors", async () => {
    let status = 409;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({
        body: dashboardPayload(),
      }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: [repositories[0]] }),
      "POST /api/v1/tenants/acme/repos/repo-1/sync": () => ({
        status,
        body: { detail: status === 409 ? "in progress" : "app not configured" },
      }),
    });
    const user = userEvent.setup();
    render(<HomePage />);

    const syncBtn = await screen.findByRole("button", { name: "Sync now" });
    await user.click(syncBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Sync is already in progress for this repository.",
    );

    status = 503;
    await user.click(syncBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Sync did not start. The server had a problem.",
    );
  });

  it("refreshes repository status after a sync-in-progress response", async () => {
    let repoReads = 0;
    const fetchMock = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({
        body: dashboardPayload(),
      }),
      "GET /api/v1/tenants/acme/repos": () => ({
        body: [
          {
            ...repositories[0],
            sync_status: ++repoReads === 1 ? "ready" : "syncing",
          },
        ],
      }),
      "POST /api/v1/tenants/acme/repos/repo-1/sync": () => ({
        status: 409,
        body: { detail: "sync already in progress" },
      }),
    });
    render(<HomePage />);
    await userEvent
      .setup()
      .click(await screen.findByRole("button", { name: "Sync now" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Sync is already in progress for this repository.",
    );
    await waitFor(() => expect(repoReads).toBe(2));
    expect(screen.getByText("Status: Syncing")).toBeVisible();
    expect(
      fetchMock.mock.calls.filter(([input]) =>
        String(input).endsWith("/acme/repos"),
      ),
    ).toHaveLength(2);
  });
});

async function syncAnswering(
  answer: () => { status?: number; body: unknown },
): Promise<ReturnType<typeof stubApi>> {
  const fetchMock = stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/dashboard": () => ({ body: dashboardPayload() }),
    "GET /api/v1/tenants/acme/repos": () => ({ body: [repositories[0]] }),
    "POST /api/v1/tenants/acme/repos/repo-1/sync": answer,
  });
  render(<HomePage />);
  await userEvent
    .setup()
    .click(await screen.findByRole("button", { name: "Sync now" }));
  return fetchMock;
}

function repositoryLoads(fetchMock: ReturnType<typeof stubApi>): number {
  return fetchMock.mock.calls.filter(([input]) =>
    String(input).endsWith("/acme/repos"),
  ).length;
}

describe("overview sync result", () => {
  const result = (
    status: string,
    errors: string[],
    counts: Record<string, number>,
  ) => ({ body: { status, errors, counts, backfill_days: 90 } });

  it("reports a failed sync as an alert in plain words", async () => {
    await syncAnswering(() =>
      result(
        "error",
        ["issues: GitHubAPIError", "pull_requests: GitHubAPIError"],
        { issues: 0, pull_requests: 0 },
      ),
    );
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "Sync failed. Not synced: issues and their comments; pull requests with their files, reviews, comments and commits.",
    );
    expect(alert).not.toHaveTextContent(/GitHubAPIError|pull_requests|Synced/);
  });

  it("warns about a partial sync, names what is missing and shows no counts", async () => {
    await syncAnswering(() =>
      result(
        "partial",
        [
          "issue 7: invalid title",
          "pr_files 3: KeyError",
          "comments/reviews 3: KeyError",
          "comments/reviews 4: KeyError",
          "commits: KeyError",
          "pr_commits 3: KeyError",
          "rules: ValueError: secret detail",
        ],
        { issues: 12, commits: 40 },
      ),
    );
    const warning = await screen.findByText(/^Sync incomplete\./);
    expect(warning).toHaveAttribute("role", "status");
    expect(warning).toHaveClass("text-[var(--warning-text)]");
    expect(warning.textContent).toBe(
      "Sync incomplete. Not fully synced: some issue titles; files of some pull requests; comments and reviews of some items; commits; commits of some pull requests. Findings were not updated.",
    );
  });

  it("says findings were not updated when only the rules failed", async () => {
    await syncAnswering(() =>
      result("error", ["rules: ValueError: secret detail"], { issues: 0 }),
    );
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Sync failed. Findings were not updated.",
    );
  });

  it("uses readable count names for a complete sync", async () => {
    await syncAnswering(() =>
      result("ready", [], {
        pull_requests: 5,
        pr_files: 40,
        pr_commits_linked: 31,
      }),
    );
    expect(
      await screen.findByText(
        "Synced (90-day backfill): 5 pull requests, 40 pull request files, 31 pull request commits.",
      ),
    ).toBeVisible();
  });

  it("does not show an unknown status as a success", async () => {
    await syncAnswering(() => result("queued", [], { issues: 3 }));
    const message = await screen.findByText(/unrecognised result/);
    expect(message).toHaveClass("text-[var(--warning-text)]");
    expect(screen.queryByText(/^Synced/)).not.toBeInTheDocument();
  });

  it.each([
    [
      "a network error",
      () => {
        throw new TypeError("Failed to fetch");
      },
    ],
    ["a gateway timeout", () => ({ status: 504, body: "upstream timeout" })],
    [
      "a JSON gateway timeout",
      () => ({ status: 504, body: { detail: "sync request timed out" } }),
    ],
    ["a bare server error", () => ({ status: 500, body: null })],
  ])(
    "says the result is unknown after %s and reloads the status",
    async (_name, answer) => {
      const fetchMock = await syncAnswering(answer);
      expect(
        await screen.findByText(
          "The sync result is unknown: the server did not confirm a result. The sync may still be running, so check the repository status before syncing again.",
        ),
      ).toBeVisible();
      await waitFor(() => expect(repositoryLoads(fetchMock)).toBe(2));
    },
  );
});

describe("overview reload after a sync", () => {
  function setup(second: () => { status?: number; body: unknown }) {
    let dashboardCalls = 0;
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    let repoCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const path = new URL(String(input)).pathname;
        const reply = (body: unknown, status = 200) =>
          Response.json(body, { status });
        if (path === "/api/v1/me") return reply(ME_READY);
        if (path.endsWith("/sync"))
          return reply({
            status: "ready",
            counts: { issues: 1 },
            errors: [],
            backfill_days: 90,
          });
        if (path.endsWith("/repos")) {
          if (++repoCalls > 1) await held;
          return reply([repositories[0]]);
        }
        if (++dashboardCalls === 1) return reply(dashboardPayload());
        await held;
        const answer = second();
        return reply(answer.body, answer.status);
      }),
    );
    render(<HomePage />);
    return { release: () => release(), user: userEvent.setup() };
  }

  const newer = () => {
    const payload = dashboardPayload();
    payload.kpis.prs_awaiting_review = kpi("prs_awaiting_review", 7, "prs", 8);
    return { body: payload };
  };

  it("keeps the numbers, the repository list and the focus while reloading", async () => {
    const { release, user } = setup(newer);
    const button = await screen.findByRole("button", { name: "Sync now" });
    await user.click(button);
    await screen.findByText(/^Synced/);

    expect(screen.queryByText("Loading dashboard…")).not.toBeInTheDocument();
    expect(
      screen.queryByText("Loading repository sync…"),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("kpi-prs_awaiting_review")).toHaveTextContent(
      "3",
    );
    expect(button).toBeInTheDocument();
    expect(button).toHaveFocus();

    await act(async () => release());
    await waitFor(() =>
      expect(screen.getByTestId("kpi-prs_awaiting_review")).toHaveTextContent(
        "7",
      ),
    );
    expect(button).toHaveFocus();
  });

  it("keeps the old numbers and offers Retry when the reload fails", async () => {
    let attempts = 0;
    const { release, user } = setup(() =>
      ++attempts === 1
        ? { status: 500, body: { detail: "Dashboard down" } }
        : newer(),
    );
    await user.click(await screen.findByRole("button", { name: "Sync now" }));
    await act(async () => release());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "The numbers below could not be refreshed. The server had a problem.",
    );
    expect(screen.getByTestId("kpi-prs_awaiting_review")).toHaveTextContent(
      "3",
    );
    const retry = screen.getByRole("button", { name: "Retry" });
    await user.click(retry);
    await waitFor(() =>
      expect(screen.getByTestId("kpi-prs_awaiting_review")).toHaveTextContent(
        "7",
      ),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("overview for new teams", () => {
  const stubOverview = (repos: unknown[] = repositories) =>
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({
        body: dashboardPayload(),
      }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: repos }),
    });
  afterEach(() => window.history.replaceState(null, "", "/"));

  it.each([
    ["installed", "GitHub App installation connected."],
    ["connected", "Signed in with GitHub."],
  ])("confirms the %s callback once", async (parameter, message) => {
    window.history.replaceState(null, "", `/?${parameter}=1&keep=yes`);
    stubOverview();
    const first = render(<HomePage />);
    expect(await screen.findByText(message)).toHaveAttribute("role", "status");
    expect(window.location.search).toBe("?keep=yes");
    first.unmount();

    render(<HomePage />);
    await screen.findByTestId("kpi-prs_awaiting_review");
    expect(screen.queryByText(message)).not.toBeInTheDocument();
  });

  it("says what to do when no repository is connected", async () => {
    stubOverview([]);
    render(<HomePage />);
    expect(
      await screen.findByRole("link", { name: "install the GitHub App" }),
    ).toHaveAttribute("href", "/install");
  });
});

describe("overview explanations", () => {
  async function renderOverview(payload: DashboardShape): Promise<void> {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/dashboard": () => ({ body: payload }),
      "GET /api/v1/tenants/acme/repos": () => ({ body: repositories }),
    });
    render(<HomePage />);
    await screen.findByTestId("kpi-prs_awaiting_review");
  }
  const card = (key: string) =>
    screen.getByTestId(`kpi-${key}`).parentElement as HTMLElement;

  it("says what each KPI and its sample size count", async () => {
    const payload = dashboardPayload();
    payload.kpis.stale_issue_count = kpi("stale_issue_count", 2, "issues", 9, {
      meta: { stale_after_days: 14 },
    });
    await renderOverview(payload);

    expect(card("prs_awaiting_review")).toHaveTextContent(
      "Open, non-draft pull requests that no person has reviewed yet.",
    );
    expect(card("stale_issue_count")).toHaveTextContent(
      "Open issues with no comment for 14 days or more, counting from when they were opened.",
    );
    expect(card("milestone_completion")).toHaveTextContent(
      "Closed issues out of all issues in the milestone Sprint 1.",
    );
    expect(card("review_concentration_hhi")).toHaveTextContent(
      "1 means one person did every review; the lower the value, the more evenly reviews are shared.",
    );
    expect(card("stale_issue_count")).toHaveTextContent(
      "Based on 9 issues on record",
    );
    expect(card("review_concentration_hhi")).toHaveTextContent(
      "Based on 9 reviews by people",
    );
  });

  it("does not name a stale limit the API did not send", async () => {
    await renderOverview(dashboardPayload());
    expect(card("stale_issue_count")).toHaveTextContent(
      "Open issues with no recent comment",
    );
    expect(card("stale_issue_count")).not.toHaveTextContent(/\d+ days/);
  });

  it("shows the As of time like Last synced, without a sample size", async () => {
    await renderOverview(dashboardPayload());
    expect(
      screen.getByText(
        "As of Dec 10, 2026, 12:00 PM UTC. KPIs are team-level only.",
      ),
    ).toBeVisible();
    expect(screen.queryByText(/sample size is/)).not.toBeInTheDocument();
  });

  it("names the module or pull request of a finding and no other evidence", async () => {
    const payload = dashboardPayload();
    payload.top_findings[0].evidence = {
      module: "backend/app/api",
      pr_number: 12,
      login: "someone",
    };
    await renderOverview(payload);
    const link = screen.getByRole("link", { name: /^Review the oldest PR/ });
    expect(link).toHaveTextContent("Module: backend/app/api · PR #12");
    expect(link).not.toHaveTextContent("someone");
  });
});

describe("overview sync button", () => {
  it("sends one request when pressed again while the sync is running", async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    let posts = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const path = new URL(String(input)).pathname;
        if (path === "/api/v1/me") return Response.json(ME_READY);
        if (path.endsWith("/repos")) return Response.json([repositories[0]]);
        if (path.endsWith("/dashboard"))
          return Response.json(dashboardPayload());
        posts += 1;
        await held;
        return Response.json({
          status: "ready",
          counts: {},
          errors: [],
          backfill_days: 90,
        });
      }),
    );
    const user = userEvent.setup();
    render(<HomePage />);
    const button = await screen.findByRole("button", { name: "Sync now" });

    await user.click(button);
    expect(button).toHaveAttribute("aria-disabled", "true");
    await user.click(button);
    expect(posts).toBe(1);

    await act(async () => release());
    await screen.findByText(/^Synced/);
  });
});

describe("overview retry with kept data", () => {
  it.each([
    [
      "dashboard",
      "Retry",
      /The numbers below could not be refreshed\. The server had a problem/,
    ],
    [
      "repos",
      "Retry repository sync",
      /Repository status could not be refreshed\. The server had a problem/,
    ],
  ])(
    "shows that a %s retry is running and announces the same failure again",
    async (failing, label, message) => {
      let calls = 0;
      let release: () => void = () => {};
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL) => {
          const path = new URL(String(input)).pathname;
          if (path === "/api/v1/me") return Response.json(ME_READY);
          if (path.endsWith("/sync"))
            return Response.json({
              status: "ready",
              counts: {},
              errors: [],
              backfill_days: 90,
            });
          if (path.endsWith(`/${failing}`) && ++calls > 1) {
            if (calls > 2)
              await new Promise<void>((resolve) => {
                release = resolve;
              });
            return Response.json({ detail: "Down" }, { status: 500 });
          }
          return Response.json(
            path.endsWith("/repos") ? [repositories[0]] : dashboardPayload(),
          );
        }),
      );
      const user = userEvent.setup();
      render(<HomePage />);
      await user.click(await screen.findByRole("button", { name: "Sync now" }));
      const first = await screen.findByRole("alert");
      expect(first).toHaveTextContent(message);

      const retry = screen.getByRole("button", { name: label });
      await user.click(retry);
      expect(screen.getByText("Retrying…")).toHaveAttribute("role", "status");
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      expect(retry).toHaveAttribute("aria-disabled", "true");
      expect(retry).toHaveFocus();
      await user.click(retry);
      expect(calls).toBe(3);

      await act(async () => release());
      const again = await screen.findByRole("alert");
      expect(again).toHaveTextContent(message);
      expect(again).not.toBe(first);
      expect(screen.queryByText("Retrying…")).not.toBeInTheDocument();
      expect(retry).toHaveFocus();
    },
  );
});

describe("overview syncing two repositories", () => {
  it("keeps each button busy until its own answer", async () => {
    const release: Record<string, () => void> = {};
    let posts = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const path = new URL(String(input)).pathname;
        if (path === "/api/v1/me") return Response.json(ME_READY);
        if (path.endsWith("/repos")) return Response.json(repositories);
        if (path.endsWith("/dashboard"))
          return Response.json(dashboardPayload());
        posts += 1;
        const repo = path.split("/").at(-2) as string;
        await new Promise<void>((resolve) => {
          release[repo] = resolve;
        });
        return Response.json({
          status: "ready",
          counts: {},
          errors: [],
          backfill_days: 90,
        });
      }),
    );
    const user = userEvent.setup();
    render(<HomePage />);
    const [first, second] = await screen.findAllByRole("button", {
      name: "Sync now",
    });

    await user.click(first);
    await user.click(second);
    await user.click(first);
    expect(posts).toBe(2);

    await act(async () => release["repo-1"]());
    await waitFor(() => expect(first).toHaveTextContent("Sync now"));
    expect(second).toHaveTextContent("Syncing…");
    expect(second).toHaveAttribute("aria-disabled", "true");

    await act(async () => release["repo-2"]());
    await waitFor(() => expect(second).toHaveTextContent("Sync now"));
  });
});

describe("overview sync result position", () => {
  afterEach(() => {
    delete (Element.prototype as Partial<Element>).scrollIntoView;
  });

  it("brings the result back into view when the refresh failure appears above it", async () => {
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    let dashboardCalls = 0;
    let release: () => void = () => {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const path = new URL(String(input)).pathname;
        if (path === "/api/v1/me") return Response.json(ME_READY);
        if (path.endsWith("/repos")) return Response.json([repositories[0]]);
        if (path.endsWith("/sync"))
          return Response.json({
            status: "ready",
            counts: {},
            errors: [],
            backfill_days: 90,
          });
        if (++dashboardCalls === 1) return Response.json(dashboardPayload());
        await new Promise<void>((resolve) => {
          release = resolve;
        });
        return Response.json({ detail: "Down" }, { status: 500 });
      }),
    );
    const user = userEvent.setup();
    render(<HomePage />);
    await user.click(await screen.findByRole("button", { name: "Sync now" }));
    await screen.findByText(/^Synced/);
    expect(scrolled).toHaveBeenCalledTimes(1);

    await act(async () => release());
    await screen.findByRole("alert");
    expect(scrolled).toHaveBeenCalledTimes(2);
  });
});
