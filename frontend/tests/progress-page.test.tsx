import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProgressPage from "@/app/(workspace)/progress/page";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

// Exact GET /api/v1/tenants/{slug}/progress?as_of=2026-12-10T12:00:00Z payloads
// captured from backend/tests/test_dashboard_progress_api.py via FastAPI TestClient.
const backendPopulatedPayload = {
  as_of: "2026-12-10T12:00:00+00:00",
  weeks: 4,
  series: [
    {
      week_start: "2026-11-12T12:00:00+00:00",
      week_end: "2026-11-19T12:00:00+00:00",
      issues_opened: 0,
      issues_closed: 0,
      prs_merged: 0,
    },
    {
      week_start: "2026-11-19T12:00:00+00:00",
      week_end: "2026-11-26T12:00:00+00:00",
      issues_opened: 0,
      issues_closed: 0,
      prs_merged: 0,
    },
    {
      week_start: "2026-11-26T12:00:00+00:00",
      week_end: "2026-12-03T12:00:00+00:00",
      issues_opened: 0,
      issues_closed: 0,
      prs_merged: 0,
    },
    {
      week_start: "2026-12-03T12:00:00+00:00",
      week_end: "2026-12-10T12:00:00+00:00",
      issues_opened: 0,
      issues_closed: 4,
      prs_merged: 2,
    },
  ],
  milestones: [
    {
      key: "milestone_completion",
      value: 50.0,
      as_of: "2026-12-10T12:00:00+00:00",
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
    as_of: "2026-12-10T12:00:00+00:00",
    n: 8,
    unit: "issues",
    weak_signal: false,
    meta: {
      window_days: 7,
      status: "known",
    },
  },
  throughput_fallback: null,
};

const backendNoMilestonesPayload = {
  as_of: "2026-12-10T12:00:00+00:00",
  weeks: 4,
  series: [
    {
      week_start: "2026-11-12T12:00:00+00:00",
      week_end: "2026-11-19T12:00:00+00:00",
      issues_opened: 0,
      issues_closed: 0,
      prs_merged: 0,
    },
    {
      week_start: "2026-11-19T12:00:00+00:00",
      week_end: "2026-11-26T12:00:00+00:00",
      issues_opened: 0,
      issues_closed: 0,
      prs_merged: 0,
    },
    {
      week_start: "2026-11-26T12:00:00+00:00",
      week_end: "2026-12-03T12:00:00+00:00",
      issues_opened: 0,
      issues_closed: 0,
      prs_merged: 0,
    },
    {
      week_start: "2026-12-03T12:00:00+00:00",
      week_end: "2026-12-10T12:00:00+00:00",
      issues_opened: 1,
      issues_closed: 0,
      prs_merged: 1,
    },
  ],
  milestones: [],
  has_milestones: false,
  scope_change: {
    key: "scope_change",
    value: null,
    as_of: "2026-12-10T12:00:00+00:00",
    n: 0,
    unit: "issues",
    weak_signal: true,
    meta: {
      window_days: 7,
      status: "unknown",
    },
  },
  throughput_fallback: {
    metric: {
      key: "throughput_per_week",
      value: 1.0,
      as_of: "2026-12-10T12:00:00+00:00",
      n: 1,
      unit: "prs/week",
      weak_signal: true,
      meta: {},
    },
    reason: "No milestones found; showing weekly throughput instead.",
  },
};

// Synthetic boundary fixtures below verify defensive UI rendering only.
const syntheticSeries = [
  {
    week_start: "2026-11-16",
    week_end: "2026-11-22T12:00:00+00:00",
    issues_opened: 3,
    issues_closed: 2,
    prs_merged: 1,
  },
  {
    week_start: "2026-11-23",
    week_end: "2026-11-29T12:00:00+00:00",
    issues_opened: 1,
    issues_closed: 4,
    prs_merged: 2,
  },
  {
    week_start: "2026-11-30",
    week_end: "2026-12-06T12:00:00+00:00",
    issues_opened: 2,
    issues_closed: 1,
    prs_merged: 0,
  },
  {
    week_start: "2026-12-07",
    week_end: "2026-12-10T12:00:00+00:00",
    issues_opened: 0,
    issues_closed: 1,
    prs_merged: 1,
  },
];

describe("progress page", () => {
  it("renders the backend Sprint 1 payload with exact 4-week series, milestone and scope change", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: backendPopulatedPayload,
      }),
    });
    render(<ProgressPage />);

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
    expect(
      screen.getByText("Last 4 weeks (issues and merged PRs)"),
    ).toBeVisible();
    expect(screen.queryByText("Weekly throughput")).not.toBeInTheDocument();
    expect(screen.getByText("Scope change")).toBeVisible();
    const scopeSection = screen
      .getByRole("heading", { name: "Scope change" })
      .closest("section")!;
    expect(scopeSection).toHaveTextContent("8 (issues) n = 8");
    expect(screen.getByRole("table")).toHaveTextContent(
      "Each weekly value is a count; its sample size n equals that count.",
    );
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(4);
    backendPopulatedPayload.series.forEach((week, index) => {
      const cells = within(rows[index]).getAllByRole("cell");
      expect(cells.map((cell) => cell.textContent)).toEqual([
        week.week_start,
        String(week.issues_opened),
        String(week.issues_closed),
        String(week.prs_merged),
      ]);
    });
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
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: backendNoMilestonesPayload,
      }),
    });
    render(<ProgressPage />);

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Weekly throughput" }),
      ).toBeVisible(),
    );
    expect(
      screen.queryByRole("heading", { name: "Milestones" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "No milestones found; showing weekly throughput instead.",
      ),
    ).toBeVisible();
    expect(screen.getByText(/1\s+prs\/week/)).toBeVisible();
    expect(screen.getByText("(n = 1)")).toBeVisible();
    expect(screen.getByTestId("scope-change-unknown")).toHaveTextContent(
      "Unknown",
    );
    expect(screen.queryByTestId("milestone-percent")).not.toBeInTheDocument();
    expect(screen.queryByText(/0\/0|NaN|0%/)).not.toBeInTheDocument();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(4);
    backendNoMilestonesPayload.series.forEach((week, index) => {
      const cells = within(rows[index]).getAllByRole("cell");
      expect(cells.map((cell) => cell.textContent)).toEqual([
        week.week_start,
        String(week.issues_opened),
        String(week.issues_closed),
        String(week.prs_merged),
      ]);
    });
  });

  it("hides defensively flagged hidden milestones and keeps throughput fallback (synthetic boundary)", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: {
          ...backendNoMilestonesPayload,
          has_milestones: true,
          milestones: [
            {
              key: "milestone_completion",
              value: null,
              as_of: "2026-12-10T12:00:00+00:00",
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
        },
      }),
    });
    render(<ProgressPage />);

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
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: {
          as_of: "2026-12-10T12:00:00+00:00",
          weeks: 4,
          series: syntheticSeries,
          has_milestones: true,
          milestones: [
            {
              key: "milestone_completion",
              value: 0,
              as_of: "2026-12-10T12:00:00+00:00",
              n: 1,
              unit: "percent",
              weak_signal: true,
              meta: {
                done: 0,
                total: 1,
                milestone: "Active",
                label: "0/1 issues",
                percent: 0,
                hidden: false,
              },
            },
            {
              key: "milestone_completion",
              value: 0,
              as_of: "2026-12-10T12:00:00+00:00",
              n: 0,
              unit: "percent",
              weak_signal: true,
              meta: {
                done: 0,
                total: 0,
                milestone: "Unused",
                label: "0/0 issues",
                percent: 0,
                hidden: false,
              },
            },
          ],
          scope_change: {
            key: "scope_change",
            value: 0,
            as_of: "2026-12-10T12:00:00+00:00",
            n: 1,
            unit: "issues",
            weak_signal: true,
            meta: { window_days: 7, status: "known" },
          },
          throughput_fallback: null,
        },
      }),
    });
    render(<ProgressPage />);
    await waitFor(() => expect(screen.getByText("Active")).toBeVisible());
    expect(screen.getByTestId("milestone-percent")).toHaveTextContent("0.0%");
    expect(screen.getByText("0/1 issues")).toBeVisible();
    expect(screen.getByText("Active").closest("li")).toHaveTextContent("n = 1");
    expect(screen.getByText("Weak signal")).toBeVisible();
    expect(screen.queryByText("Unused")).not.toBeInTheDocument();
    expect(screen.queryByText("0/0 issues")).not.toBeInTheDocument();
  });

  it("keeps all-zero weeks and a long ISO label readable (synthetic boundary)", async () => {
    const zeroSeries = syntheticSeries.map((week, index) => ({
      ...week,
      week_start:
        index === 0 ? "2026-11-16T00:00:00.000000+00:00" : week.week_start,
      issues_opened: 0,
      issues_closed: 0,
      prs_merged: 0,
    }));
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: {
          as_of: "2026-12-10T12:00:00+00:00",
          weeks: 4,
          series: zeroSeries,
          has_milestones: false,
          milestones: [],
          scope_change: {
            key: "scope_change",
            value: null,
            as_of: "2026-12-10T12:00:00+00:00",
            n: 0,
            unit: "issues",
            weak_signal: true,
            meta: { window_days: 7, status: "unknown" },
          },
          throughput_fallback: null,
        },
      }),
    });
    render(<ProgressPage />);
    await waitFor(() =>
      expect(screen.getByText(zeroSeries[0].week_start)).toBeVisible(),
    );
    expect(screen.getByText(zeroSeries[0].week_start)).toHaveClass("break-all");
    const cells = screen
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
