import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProgressPage from "@/app/(workspace)/progress/page";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

const AS_OF = "2026-12-10T12:00:00.123456+00:00";
const TABLE_NOTE =
  "Each weekly value is a count; its sample size n equals that count. All bars share one scale.";
const FALLBACK_REASON =
  "No milestones found; showing weekly throughput instead.";

const week = (
  week_start: string,
  week_end: string,
  issues_opened: number,
  issues_closed: number,
  prs_merged: number,
) => ({ week_start, week_end, issues_opened, issues_closed, prs_merged });

// Exact GET /api/v1/tenants/{slug}/progress?as_of=2026-12-10T12:00:00Z payloads
// captured from backend/tests/test_dashboard_progress_api.py via FastAPI TestClient.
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
    week("2026-12-03T12:00:00+00:00", AS_OF, 1, 0, 1),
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

function renderProgress(body: Record<string, unknown>) {
  stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/progress": () => ({ body }),
  });
  return render(<ProgressPage />);
}

function renderReplayProgress(
  current: Record<string, unknown>,
  historical: Record<string, unknown>,
) {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
      const raw =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      const parsed = new URL(raw);
      const key = `${(init?.method ?? "GET").toUpperCase()} ${parsed.pathname}`;
      if (key === "GET /api/v1/me")
        return {
          ok: true,
          status: 200,
          json: async () => ME_READY,
        } as Response;
      return {
        ok: true,
        status: 200,
        json: async () =>
          parsed.searchParams.has("as_of") ? historical : current,
      } as Response;
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return { ...render(<ProgressPage />), fetchMock };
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
    expect(cells.slice(1).map((cell) => cell.textContent)).toEqual([
      String(item.issues_opened),
      String(item.issues_closed),
      String(item.prs_merged),
    ]);
  });
  return rows;
}

describe("progress page", () => {
  it("renders an accessible eight-week Repo Replay from current and historical Progress metadata", async () => {
    const historical = {
      ...backendPopulatedPayload,
      as_of: "2026-11-12T12:00:00.123456+00:00",
      series: [
        week(
          "2026-10-15T12:00:00.123456+00:00",
          "2026-10-22T12:00:00.123456+00:00",
          1,
          2,
          3,
        ),
        week(
          "2026-10-22T12:00:00.123456+00:00",
          "2026-10-29T12:00:00.123456+00:00",
          2,
          3,
          4,
        ),
        week(
          "2026-10-29T12:00:00.123456+00:00",
          "2026-11-05T12:00:00.123456+00:00",
          3,
          4,
          5,
        ),
        week(
          "2026-11-05T12:00:00.123456+00:00",
          "2026-11-12T12:00:00.123456+00:00",
          4,
          5,
          6,
        ),
      ],
    };
    const { fetchMock } = renderReplayProgress(
      backendPopulatedPayload,
      historical,
    );

    const replayTable = await waitFor(() =>
      screen.getByRole("table", {
        name: /Repo Replay for the latest 8 weeks/i,
      }),
    );
    expect(replayTable).toHaveAccessibleName(
      /Repo Replay for the latest 8 weeks/i,
    );
    expect(within(replayTable).getAllByRole("row")).toHaveLength(9);
    expect(screen.getByText(/Metadata only/)).toBeVisible();
    expect(
      screen.getByText(/never reads source code, diffs, or patches/),
    ).toBeVisible();
    expect(within(replayTable).getByText("2026-10-15")).toBeVisible();
    expect(within(replayTable).getByText("2026-12-03")).toBeVisible();
    const replayUrl = fetchMock.mock.calls
      .map(
        ([input]) =>
          new URL(
            typeof input === "string" ? input : input.toString(),
            "http://localhost",
          ),
      )
      .find((url) => url.searchParams.has("as_of"));
    expect(replayUrl?.searchParams.get("as_of")).toBe(
      "2026-11-12T12:00:00.123456+00:00",
    );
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
    expect(scopeSection).toHaveTextContent("8 (issues) n = 8");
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
      .flatMap((row) => within(row).getAllByRole("cell").slice(1));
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
});
