import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProgressPage from "@/app/(workspace)/progress/page";
import { RepoReplay } from "@/features/progress/RepoReplay";
import * as session from "@/shared/api/session";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const AS_OF = "2026-12-10T12:00:00.123456+00:00";
const BOUNDARY = "2026-11-12T12:00:00.123456+00:00";
const HISTORICAL_QUERY = `?as_of=${encodeURIComponent(BOUNDARY)}`;
const TABLE_NOTE =
  "Issues and pull requests are counts, and their bars share one scale. First review is a median of hours; n is how many pull requests it rests on.";
const FALLBACK_REASON =
  "No milestones found; showing weekly throughput instead.";

const week = (
  week_start: string,
  week_end: string,
  issues_opened: number,
  issues_closed: number,
  prs_merged: number,
) => ({ week_start, week_end, issues_opened, issues_closed, prs_merged });

// Derived from the backend Progress fixtures, with a six-digit timestamp.
const leadingZeroWeeks = [
  week(
    "2026-11-12T12:00:00.123456+00:00",
    "2026-11-19T12:00:00.123456+00:00",
    0,
    0,
    0,
  ),
  week(
    "2026-11-19T12:00:00.123456+00:00",
    "2026-11-26T12:00:00.123456+00:00",
    0,
    0,
    0,
  ),
  week(
    "2026-11-26T12:00:00.123456+00:00",
    "2026-12-03T12:00:00.123456+00:00",
    0,
    0,
    0,
  ),
];

const backendPopulatedPayload = {
  as_of: AS_OF,
  weeks: 4,
  series: [
    ...leadingZeroWeeks,
    week("2026-12-03T12:00:00.123456+00:00", AS_OF, 0, 4, 2),
  ],
  milestones: [
    {
      key: "milestone_completion",
      value: 50.0,
      as_of: AS_OF,
      n: 8,
      unit: "percent",
      weak_signal: false,
      meta: {
        done: 4,
        total: 8,
        milestone: "Sprint 1",
        label: "4/8 issues",
        percent: 50.0,
        hidden: false,
      },
    },
  ],
  has_milestones: true,
  scope_change: {
    key: "scope_change",
    value: 8.0,
    as_of: AS_OF,
    n: 8,
    unit: "issues",
    weak_signal: false,
    meta: { window_days: 7, status: "known" },
  },
  throughput_fallback: null,
};

const backendNoMilestonesPayload = {
  as_of: AS_OF,
  weeks: 4,
  series: [
    ...leadingZeroWeeks,
    week("2026-12-03T12:00:00.123456+00:00", AS_OF, 1, 0, 1),
  ],
  milestones: [],
  has_milestones: false,
  scope_change: {
    key: "scope_change",
    value: null,
    as_of: AS_OF,
    n: 0,
    unit: "issues",
    weak_signal: true,
    meta: { window_days: 7, status: "unknown" },
  },
  throughput_fallback: {
    metric: {
      key: "throughput_per_week",
      value: 1.0,
      as_of: AS_OF,
      n: 1,
      unit: "prs/week",
      weak_signal: true,
      meta: {},
    },
    reason: FALLBACK_REASON,
  },
};

const namedMilestone = (name: string) => ({
  ...backendPopulatedPayload.milestones[0],
  meta: { ...backendPopulatedPayload.milestones[0].meta, milestone: name },
});

function renderProgress(body: Record<string, unknown>) {
  stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/progress": () => ({ body }),
  });
  return render(<ProgressPage />);
}

const dates = ["10-15", "10-22", "10-29", "11-05", "11-12"].map(
  (date) => `2026-${date}T12:00:00.123456+00:00`,
);
const history = {
  ...backendNoMilestonesPayload,
  as_of: BOUNDARY,
  scope_change: { ...backendNoMilestonesPayload.scope_change, as_of: BOUNDARY },
  throughput_fallback: null,
  series: dates
    .slice(0, 4)
    .map((date, index) =>
      week(date, dates[index + 1], index + 1, index + 2, index + 3),
    ),
};

function renderReplayProgress(
  historyResponse: (url: URL) => Response | Promise<Response> = () =>
    Response.json(history),
  current = backendPopulatedPayload,
) {
  const requests: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string) => {
      const url = new URL(input);
      requests.push(url);
      if (url.pathname === "/api/v1/me") return Response.json(ME_READY);
      if (!/^\/api\/v1\/tenants\/(acme|beta)\/progress$/.test(url.pathname)) {
        throw new Error(`Unexpected request: ${url}`);
      }
      return url.searchParams.has("as_of")
        ? historyResponse(url)
        : Response.json(current);
    }),
  );
  return { ...render(<ProgressPage />), requests };
}

const toggle = () => screen.getByRole("button", { name: "Repo Replay" });
const previous = () => screen.getByRole("button", { name: "Previous week" });
const next = () => screen.getByRole("button", { name: "Next week" });
const weeks = () => screen.findAllByRole("radio");
const selected = () => screen.getByRole("heading", { name: /selected week/i });

function expectCounts(counts: number[]) {
  expect(
    screen.getByText("Issues opened", { selector: "dt" }).nextElementSibling,
  ).toHaveTextContent(new RegExp(`^${counts[0]}$`));
  expect(
    screen.getByText("Issues by latest recorded closure", { selector: "dt" })
      .nextElementSibling,
  ).toHaveTextContent(new RegExp(`^${counts[1]}$`));
  expect(
    screen.getByText("PRs merged", { selector: "dt" }).nextElementSibling,
  ).toHaveTextContent(new RegExp(`^${counts[2]}$`));
}

function assertSeriesRows(expected: typeof backendPopulatedPayload.series) {
  const rows = within(screen.getByTestId("weekly-progress-table"))
    .getAllByRole("row")
    .slice(1);
  expect(rows).toHaveLength(expected.length);
  expected.forEach((item, index) => {
    const cells = within(rows[index]).getAllByRole("cell");
    const timeEl = cells[0].querySelector("time");
    expect(timeEl).toHaveAttribute("datetime", item.week_start);
    expect(timeEl).toHaveAttribute("title", item.week_start);
    expect(timeEl).toHaveTextContent(item.week_start.slice(0, 10));
    expect(timeEl).toHaveTextContent(
      new Date(item.week_start).toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
        timeZone: "UTC",
      }),
    );
    expect(cells.slice(1).map((cell) => cell.textContent)).toEqual([
      String(item.issues_opened),
      String(item.issues_closed),
      String(item.prs_merged),
      // These payloads carry no review times.
      "—No review",
    ]);
  });
  return rows;
}

describe("progress page", () => {
  it("loads exact history only on expansion and selects weeks without refetching", async () => {
    const user = userEvent.setup();
    const { requests } = renderReplayProgress();
    await screen.findByTestId("weekly-progress-table");
    expect(toggle()).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    expect(requests.map((url) => url.search)).toEqual(["", "?weeks=8"]);

    await user.click(toggle());
    const radios = await weeks();
    expect(toggle()).toHaveAttribute("aria-expanded", "true");
    expect(radios).toHaveLength(8);
    expect(radios[7]).toBeChecked();
    expect(selected()).toHaveTextContent("Dec 3, 2026 – Dec 10, 2026");
    expect(next()).toHaveAttribute("aria-disabled", "true");
    expectCounts([0, 4, 2]);

    await user.click(radios[1]);
    expect(radios[1]).toBeChecked();
    expectCounts([2, 3, 4]);
    await user.keyboard("{ArrowLeft}");
    expect(radios[0]).toBeChecked();
    expect(radios[0]).toHaveFocus();
    expect(previous()).toHaveAttribute("aria-disabled", "true");
    expectCounts([1, 2, 3]);
    await user.click(next());
    expect(radios[1]).toBeChecked();
    await user.click(previous());
    expect(radios[0]).toBeChecked();
    await user.click(toggle());
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    await user.click(toggle());
    const reopenedWeeks = await weeks();
    expect(reopenedWeeks[0]).toBeChecked();
    await user.tab();
    expect(reopenedWeeks[0]).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    expect(reopenedWeeks[7]).toBeChecked();
    expect(reopenedWeeks[7]).toHaveFocus();

    expect(requests.map((url) => url.pathname + url.search)).toEqual([
      "/api/v1/me",
      "/api/v1/tenants/acme/progress?weeks=8",
      `/api/v1/tenants/acme/progress${HISTORICAL_QUERY}`,
    ]);
    expect(requests[2].searchParams.get("as_of")).toBe(BOUNDARY);
    assertSeriesRows(backendPopulatedPayload.series);
  });

  it("announces a failed history request and retries only history", async () => {
    const user = userEvent.setup();
    const response = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({ detail: "Unavailable" }, { status: 503 }),
      )
      .mockResolvedValueOnce(Response.json(history));
    const { requests } = renderReplayProgress(response);
    await user.click(
      await screen.findByRole("button", { name: "Repo Replay" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /could not load earlier weeks/i,
    );
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    assertSeriesRows(backendPopulatedPayload.series);
    await user.click(screen.getByRole("button", { name: "Retry history" }));
    expect(await weeks()).toHaveLength(8);
    expect(requests.map((url) => url.search)).toEqual([
      "",
      "?weeks=8",
      HISTORICAL_QUERY,
      HISTORICAL_QUERY,
    ]);
  });

  it("rejects incomplete history without hiding four-week Progress", async () => {
    const user = userEvent.setup();
    renderReplayProgress(() =>
      Response.json({ ...history, series: history.series.slice(1) }),
    );
    await user.click(
      await screen.findByRole("button", { name: "Repo Replay" }),
    );
    expect(
      await screen.findByText(/earlier weeks are incomplete or invalid/i),
    ).toBeVisible();
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    assertSeriesRows(backendPopulatedPayload.series);
  });

  it("does not request history for an incomplete current window", async () => {
    const user = userEvent.setup();
    const current = { ...backendPopulatedPayload, series: leadingZeroWeeks };
    const { requests } = renderReplayProgress(undefined, current);
    await user.click(
      await screen.findByRole("button", { name: "Repo Replay" }),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      /current Progress window is invalid/i,
    );
    expect(requests.map((url) => url.search)).toEqual(["", "?weeks=8"]);
    assertSeriesRows(current.series);
  });

  it("resets selection when the current Progress response changes", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json(history)),
    );
    const { rerender } = render(
      <RepoReplay slug="acme" current={backendPopulatedPayload} />,
    );
    await user.click(toggle());
    const initialWeeks = await weeks();
    await user.click(initialWeeks[0]);
    expect(initialWeeks[0]).toBeChecked();

    const updated = {
      ...backendPopulatedPayload,
      series: backendPopulatedPayload.series.map((item, index) =>
        index === 3
          ? { ...item, issues_opened: 80, issues_closed: 81, prs_merged: 82 }
          : item,
      ),
    };
    rerender(<RepoReplay slug="acme" current={updated} />);
    expect(toggle()).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
    await user.click(toggle());
    const refreshedWeeks = await weeks();
    expect(refreshedWeeks[7]).toBeChecked();
    expectCounts([80, 81, 82]);
  });

  it("shows all eight weeks and exact zero counts when activity is zero", async () => {
    const user = userEvent.setup();
    const zero = (item: (typeof history.series)[number]) =>
      week(item.week_start, item.week_end, 0, 0, 0);
    renderReplayProgress(
      () => Response.json({ ...history, series: history.series.map(zero) }),
      {
        ...backendPopulatedPayload,
        series: backendPopulatedPayload.series.map(zero),
      },
    );
    await user.click(
      await screen.findByRole("button", { name: "Repo Replay" }),
    );
    expect(await weeks()).toHaveLength(8);
    expectCounts([0, 0, 0]);
  });

  it("resets on a tenant change and ignores the earlier tenant's delayed history", async () => {
    const user = userEvent.setup();
    const useMe = vi.spyOn(session, "useMe");
    const setTenant = (tenant_slug: string) =>
      useMe.mockReturnValue({
        state: {
          status: "ready",
          me: { ...ME_READY, role: "owner", tenant_slug },
        },
        reload: vi.fn(),
      });
    setTenant("acme");
    let resolveOld!: (body: Response) => void;
    const old = new Promise<Response>((resolve) => {
      resolveOld = resolve;
    });
    const { rerender, requests } = renderReplayProgress((url) =>
      url.pathname.includes("/acme/") ? old : Response.json(history),
    );
    const open = () =>
      user.click(screen.getByRole("button", { name: "Repo Replay" }));
    await screen.findByTestId("weekly-progress-table");
    await open();
    expect(screen.getByRole("status")).toHaveTextContent(
      /loading earlier weeks/i,
    );
    setTenant("beta");
    rerender(<ProgressPage />);
    await screen.findByTestId("weekly-progress-table");
    expect(toggle()).toHaveAttribute("aria-expanded", "false");
    await open();
    const radios = await weeks();
    expect(radios[7]).toBeChecked();
    await user.click(radios[0]);
    await act(async () =>
      resolveOld(Response.json({ ...history, series: [] })),
    );
    expectCounts([1, 2, 3]);
    expect(
      requests
        .filter((url) => url.searchParams.has("as_of"))
        .map((url) => url.pathname),
    ).toEqual([
      "/api/v1/tenants/acme/progress",
      "/api/v1/tenants/beta/progress",
    ]);
  });

  it("renders the backend Sprint 1 payload with exact 4-week series, milestone and scope change", async () => {
    renderProgress(backendPopulatedPayload);

    await waitFor(() =>
      expect(screen.getByTestId("milestone-percent")).toHaveTextContent(
        "50.0%",
      ),
    );
    expect(screen.getByText("Sprint 1")).toBeVisible();
    expect(screen.getByTestId("milestone-label")).toHaveTextContent(
      "4/8 issues",
    );
    expect(screen.getByText("Sprint 1").closest("li")).toHaveTextContent(
      "n = 8",
    );
    expect(screen.queryByText("Weak signal")).not.toBeInTheDocument();
    expect(screen.queryByText("Weekly throughput")).not.toBeInTheDocument();
    const scopeSection = screen
      .getByRole("heading", { name: "Scope change" })
      .closest("section")!;
    expect(scopeSection).toHaveTextContent(
      "8 issues were assigned to a milestone in the last 7 days.",
    );
    expect(scopeSection).toHaveTextContent(
      "n = 8 issues with a recorded assignment time",
    );
    const table = screen.getByTestId("weekly-progress-table");
    expect(table).toHaveAccessibleDescription(TABLE_NOTE);
    expect(
      table.closest("[data-testid='weekly-table-scroll']"),
    ).not.toContainElement(screen.getByText(TABLE_NOTE));
    const rows = assertSeriesRows(backendPopulatedPayload.series);
    const lastRowCells = within(rows[3]).getAllByRole("cell");
    expect(lastRowCells[1].querySelector("div[style]")).toHaveStyle({
      width: "0%",
    });
    expect(lastRowCells[2].querySelector("div[style]")).toHaveStyle({
      width: "100%",
    });
    expect(lastRowCells[3].querySelector("div[style]")).toHaveStyle({
      width: "50%",
    });
  });

  it("exposes the weekly table scroll container as a focusable named region", async () => {
    renderProgress(backendPopulatedPayload);

    const region = await screen.findByRole("region", {
      name: "Weekly progress table",
    });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toContainElement(
      screen.getByTestId("weekly-progress-table"),
    );
  });

  it("renders the backend dash-none payload without milestones and with throughput fallback", async () => {
    renderProgress(backendNoMilestonesPayload);

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Weekly throughput" }),
      ).toBeVisible(),
    );
    expect(
      screen.queryByRole("heading", { name: "Milestones" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(FALLBACK_REASON)).toBeVisible();
    expect(screen.getByText(/1\s+prs\/week/)).toBeVisible();
    expect(screen.getByText("(n = 1)")).toBeVisible();
    expect(screen.getByTestId("scope-change-unknown")).toHaveTextContent(
      "Unknown",
    );
    expect(screen.queryByTestId("milestone-percent")).not.toBeInTheDocument();
    expect(screen.queryByText(/0\/0|NaN|0%/)).not.toBeInTheDocument();
    assertSeriesRows(backendNoMilestonesPayload.series);
  });

  it("hides defensively flagged hidden milestones and keeps throughput fallback (synthetic boundary)", async () => {
    renderProgress({
      ...backendNoMilestonesPayload,
      has_milestones: true,
      milestones: [
        {
          key: "milestone_completion",
          value: null,
          as_of: AS_OF,
          n: 0,
          unit: "percent",
          weak_signal: true,
          meta: {
            done: 0,
            total: 0,
            milestone: "Hidden",
            label: "0/0 issues",
            percent: null,
            hidden: true,
          },
        },
      ],
    });

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Weekly throughput" }),
      ).toBeVisible(),
    );
    expect(
      screen.queryByRole("heading", { name: "Milestones" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Hidden")).not.toBeInTheDocument();
    expect(screen.queryByText(/0\/0|NaN|0%/)).not.toBeInTheDocument();
  });

  it("keeps valid zero-percent milestones and hides unused ones (synthetic boundary)", async () => {
    const milestone = (name: string, n: number) => ({
      key: "milestone_completion",
      value: 0,
      as_of: AS_OF,
      n,
      unit: "percent",
      weak_signal: true,
      meta: {
        done: 0,
        total: n,
        milestone: name,
        label: `0/${n} issues`,
        percent: 0,
        hidden: false,
      },
    });
    renderProgress({
      ...backendPopulatedPayload,
      milestones: [milestone("Active", 1), milestone("Unused", 0)],
    });

    await waitFor(() => expect(screen.getByText("Active")).toBeVisible());
    expect(screen.getByTestId("milestone-percent")).toHaveTextContent("0.0%");
    expect(screen.getByText("0/1 issues")).toBeVisible();
    expect(screen.getByText("Active").closest("li")).toHaveTextContent("n = 1");
    expect(screen.getByText("Weak signal")).toBeVisible();
    expect(screen.queryByText("Unused")).not.toBeInTheDocument();
    expect(screen.queryByText("0/0 issues")).not.toBeInTheDocument();
  });

  it("keeps all-zero weeks readable and preserves non-date long labels (synthetic boundary)", async () => {
    const longLabel = "week-2026-11-16-unbroken-label-value";
    const zeroSeries = [
      week(longLabel, "2026-11-19T12:00:00+00:00", 0, 0, 0),
      ...leadingZeroWeeks.slice(1),
      week("2026-12-03T12:00:00+00:00", AS_OF, 0, 0, 0),
    ];
    renderProgress({
      ...backendNoMilestonesPayload,
      series: zeroSeries,
      throughput_fallback: null,
    });

    await waitFor(() =>
      expect(
        within(screen.getByTestId("weekly-progress-table")).getByText(
          longLabel,
        ),
      ).toBeVisible(),
    );
    expect(
      within(screen.getByTestId("weekly-progress-table"))
        .getByText(longLabel)
        .closest("td"),
    ).toHaveClass("break-all");
    const cells = within(screen.getByTestId("weekly-progress-table"))
      .getAllByRole("row")
      .slice(1)
      .flatMap((row) => within(row).getAllByRole("cell").slice(1, 4));
    expect(cells).toHaveLength(12);
    cells.forEach((cell) => {
      expect(cell).toHaveTextContent("0");
      expect(cell.querySelector("div[style]")).toHaveStyle({ width: "0%" });
    });
    expect(
      screen.queryByRole("heading", { name: "Milestones" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/NaN|0\/0/)).not.toBeInTheDocument();
  });

  it("downloads progress.md via authenticated Blob fetch and revokes object URL", async () => {
    const createObjectURL = vi.fn(() => "blob:mock-progress-report");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      value: createObjectURL,
      configurable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: revokeObjectURL,
      configurable: true,
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    const fetchMock = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: backendPopulatedPayload,
      }),
      "GET /api/v1/tenants/acme/exports/progress.md": () => ({
        status: 200,
        headers: { "Content-Type": "text/markdown" },
        body: "# Progress Report\n\nAll good.",
      }),
    });

    const user = userEvent.setup();
    render(<ProgressPage />);

    const exportBtn = await screen.findByRole("button", {
      name: "Export Markdown",
    });
    await user.click(exportBtn);

    await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:mock-progress-report");
    const exportCall = fetchMock.mock.calls.find(([input]) =>
      String(input).endsWith("/exports/progress.md"),
    );
    expect(exportCall?.[1]).toMatchObject({ credentials: "include" });
  });

  it("shows an inline error when Export Markdown fails", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: backendPopulatedPayload,
      }),
      "GET /api/v1/tenants/acme/exports/progress.md": () => ({
        status: 500,
        body: { detail: "Export unavailable" },
      }),
    });
    const user = userEvent.setup();
    render(<ProgressPage />);

    await user.click(
      await screen.findByRole("button", { name: "Export Markdown" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Export unavailable",
    );
  });

  it("renders Milestone Forecast cards for ok and weak_signal statuses", async () => {
    renderProgress({
      ...backendPopulatedPayload,
      milestones: ["Sprint 1", "Sprint 2"].map(namedMilestone),
      milestone_forecasts: [
        {
          milestone: "Sprint 1",
          status: "ok",
          remaining: 4,
          weeks_of_data: 8,
          p50_weeks: 2,
          p80_weeks: 4,
          prob_finish_by_deadline: 0.75,
          median_weekly_closes: 2,
        },
        {
          milestone: "Sprint 2",
          status: "weak_signal",
          remaining: 6,
          weeks_of_data: 3,
          p50_weeks: 3,
          p80_weeks: 5,
          prob_finish_by_deadline: 0.5,
          median_weekly_closes: 2,
        },
      ],
    });

    const section = (
      await screen.findByRole("heading", { name: "Milestones" })
    ).closest("section")!;
    expect(
      within(section).getByText("Sprint 1", { selector: "p" }),
    ).toBeVisible();
    expect(within(section).queryByText(/^ok$/i)).not.toBeInTheDocument();
    expect(within(section).getByText("2–4 weeks")).toBeVisible();
    expect(within(section).getByText("75%")).toBeVisible();
    expect(
      within(section).getByText("Sprint 2", { selector: "p" }),
    ).toBeVisible();
    expect(within(section).getByText("Weak signal")).toBeVisible();
    expect(within(section).queryByText("3–5 weeks")).not.toBeInTheDocument();
    expect(
      within(section).getByText(
        "No forecast range yet: 3 of the 6 weeks of history it needs.",
      ),
    ).toBeVisible();
  });
});

describe("progress forecasts without a finish estimate", () => {
  const forecast = (
    status: string,
    estimate: number | null,
    extra: Record<string, unknown> = {},
  ) => ({
    milestone: "Sprint 9",
    status,
    remaining: 4,
    weeks_of_data: 8,
    p50_weeks: estimate,
    p80_weeks: estimate,
    prob_finish_by_deadline: null,
    median_weekly_closes: 0,
    ...extra,
  });

  async function card(item: Record<string, unknown>) {
    renderProgress({
      ...backendPopulatedPayload,
      milestones: [namedMilestone("Sprint 9")],
      milestone_forecasts: [item],
    });
    return (await screen.findByText("Sprint 9", { selector: "p" })).closest(
      "li",
    )!;
  }

  it("says why an ok forecast has no estimate, without a success badge", async () => {
    const item = await card(forecast("ok", null));

    expect(item).toHaveTextContent(
      "Too few issues of this milestone were closed in the last 8 weeks to estimate a finish.",
    );
    expect(within(item).getByText("No estimate")).not.toHaveClass(
      "bg-[var(--success-soft)]",
    );
    expect(within(item).queryByText("ok")).not.toBeInTheDocument();
  });

  it("shows a completed milestone as completed only", async () => {
    const item = await card(
      forecast("complete", 0, {
        remaining: 0,
        weeks_of_data: 2,
        prob_finish_by_deadline: 1,
      }),
    );

    expect(item).toHaveTextContent("All issues in this milestone are closed.");
    expect(item).not.toHaveTextContent(/weeks|probability|Weak signal/);
  });
});

describe("progress scope change wording", () => {
  it.each([
    [
      0,
      { window_days: 7 },
      "No issues were assigned to a milestone in the last 7 days.",
    ],
    [
      1,
      { window_days: 14 },
      "1 issue was assigned to a milestone in the last 14 days.",
    ],
    [2, {}, "2 issues were assigned to a milestone."],
  ])("describes %i with %o", async (value, meta, sentence) => {
    renderProgress({
      ...backendPopulatedPayload,
      scope_change: {
        ...backendPopulatedPayload.scope_change,
        value,
        meta: { ...meta, status: "known" },
      },
    });

    expect(await screen.findByText(sentence)).toBeVisible();
  });
});

describe("progress weekly table week column", () => {
  it("keeps the week cells in place while the table scrolls sideways", async () => {
    renderProgress(backendPopulatedPayload);

    const table = await screen.findByTestId("weekly-progress-table");
    const rows = within(table).getAllByRole("row");
    const first = [
      within(table).getByRole("columnheader", { name: "Week starting" }),
      ...rows.slice(1).map((row) => within(row).getAllByRole("cell")[0]),
    ];
    first.forEach((cell) => {
      expect(cell).toHaveClass("sticky", "left-0", "bg-[var(--surface)]");
    });
  });
});

describe("progress load errors and keyboard focus", () => {
  const down = () => Response.json({ detail: "Down" }, { status: 500 });

  function stubFetch(
    handler: (url: URL) => Response | undefined | Promise<Response | undefined>,
  ) {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        const url = new URL(input);
        if (url.pathname === "/api/v1/me") return Response.json(ME_READY);
        return (
          (await handler(url)) ??
          Response.json(
            url.searchParams.has("as_of") ? history : backendPopulatedPayload,
          )
        );
      }),
    );
  }

  it("announces a load error and returns focus after each retry", async () => {
    let calls = 0;
    stubFetch(() => (++calls < 3 ? down() : undefined));
    const user = userEvent.setup();
    render(<ProgressPage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /The server had a problem/,
    );
    expect(document.body).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Retry" })).toHaveFocus(),
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      /The server had a problem/,
    );

    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: /^Last 4 weeks/ }),
      ).toHaveFocus(),
    );
  });

  it.each([
    ["success", () => new Response("# Report")],
    ["server error", down],
    [
      "network error",
      () => {
        throw new TypeError("offline");
      },
    ],
  ])(
    "keeps focus on Export Markdown through a %s and sends one request",
    async (_outcome, respond) => {
      Object.defineProperty(URL, "createObjectURL", {
        value: () => "blob:x",
        configurable: true,
      });
      Object.defineProperty(URL, "revokeObjectURL", {
        value: () => {},
        configurable: true,
      });
      vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
        () => {},
      );
      let release: () => void = () => {};
      let exports = 0;
      stubFetch(async (url) => {
        if (!url.pathname.endsWith("/progress.md")) return undefined;
        exports += 1;
        await new Promise<void>((resolve) => {
          release = resolve;
        });
        return respond();
      });
      const user = userEvent.setup();
      render(<ProgressPage />);
      const button = await screen.findByRole("button", {
        name: "Export Markdown",
      });

      await user.click(button);
      expect(button).toHaveTextContent("Exporting…");
      expect(button).toHaveAttribute("aria-disabled", "true");
      expect(button).toHaveFocus();
      await user.keyboard("{Enter}");
      expect(exports).toBe(1);

      await act(async () => release());
      await waitFor(() => expect(button).toHaveTextContent("Export Markdown"));
      expect(button).toHaveFocus();
    },
  );

  it("keeps focus on the week buttons at both ends of Replay", async () => {
    stubFetch(() => undefined);
    const user = userEvent.setup();
    render(<ProgressPage />);
    await user.click(
      await screen.findByRole("button", { name: "Repo Replay" }),
    );
    const radios = await weeks();

    await user.click(radios[1]);
    await user.click(previous());
    expect(radios[0]).toBeChecked();
    expect(previous()).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(radios[0]).toBeChecked();

    await user.click(radios[6]);
    await user.click(next());
    expect(radios[7]).toBeChecked();
    expect(next()).toHaveFocus();
  });

  it("returns focus after Retry history", async () => {
    let calls = 0;
    stubFetch((url) =>
      url.searchParams.has("as_of") && ++calls < 3 ? down() : undefined,
    );
    const user = userEvent.setup();
    render(<ProgressPage />);
    await user.click(
      await screen.findByRole("button", { name: "Repo Replay" }),
    );
    const retry = () => screen.getByRole("button", { name: "Retry history" });
    await screen.findByRole("alert");

    await user.click(retry());
    await waitFor(() => expect(retry()).toHaveFocus());

    await user.keyboard("{Enter}");
    const radios = await weeks();
    await waitFor(() => expect(radios[7]).toHaveFocus());
  });
});
