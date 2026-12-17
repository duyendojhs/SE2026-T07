import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ProgressPage from "@/app/(workspace)/progress/page";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

const series = [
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
  it("renders the 4-week series, visible milestones with counts and percent", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: {
          as_of: "2026-12-10T12:00:00+00:00",
          weeks: 4,
          series,
          has_milestones: true,
          milestones: [
            {
              key: "milestone_completion:1",
              value: 50.0,
              as_of: "2026-12-10T12:00:00+00:00",
              n: 8,
              unit: "percent",
              weak_signal: false,
              meta: {
                done: 4,
                total: 8,
                milestone: "Sprint 2",
                label: "4/8 issues",
                percent: 50.0,
                hidden: false,
              },
            },
            {
              key: "milestone_completion:2",
              value: null,
              as_of: "2026-12-10T12:00:00+00:00",
              n: 0,
              unit: "percent",
              weak_signal: true,
              meta: {
                done: 0,
                total: 0,
                milestone: "Empty",
                label: "0/0 issues",
                percent: null,
                hidden: true,
              },
            },
          ],
          scope_change: {
            key: "scope_change",
            value: 12.5,
            as_of: "2026-12-10T12:00:00+00:00",
            n: 7,
            unit: "percent",
            weak_signal: false,
            meta: { status: "ok" },
          },
          throughput_fallback: null,
        },
      }),
    });
    render(<ProgressPage />);

    await waitFor(() =>
      expect(screen.getByTestId("milestone-percent")).toHaveTextContent(
        "50.0%",
      ),
    );
    expect(screen.getByTestId("milestone-label")).toHaveTextContent(
      "4/8 issues",
    );
    expect(screen.getByText("n = 8")).toBeVisible();
    expect(screen.queryByText("Empty")).not.toBeInTheDocument();
    expect(screen.getByText("2026-11-16")).toBeVisible();
    expect(screen.getByText("2026-12-07")).toBeVisible();
    expect(
      screen.getByText("Last 4 weeks (issues and merged PRs)"),
    ).toBeVisible();
    expect(screen.getByText("Scope change")).toBeVisible();
    expect(screen.getByText("12.5")).toBeVisible();
    expect(screen.getByRole("table")).toHaveTextContent(
      "Each weekly value is a count; its sample size n equals that count.",
    );
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(4);
    series.forEach((week, index) => {
      const cells = within(rows[index]).getAllByRole("cell");
      expect(cells.map((cell) => cell.textContent)).toEqual([
        week.week_start,
        String(week.issues_opened),
        String(week.issues_closed),
        String(week.prs_merged),
      ]);
    });
    const maxCell = within(rows[1]).getAllByRole("cell")[2];
    expect(maxCell.querySelector("div[style]")).toHaveStyle({ width: "100%" });
    const zeroCell = within(rows[2]).getAllByRole("cell")[3];
    expect(zeroCell.querySelector("div[style]")).toHaveStyle({ width: "0%" });
  });

  it("shows throughput when every milestone is hidden and scope is unknown", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: {
          as_of: "2026-12-10T12:00:00+00:00",
          weeks: 4,
          series,
          has_milestones: true,
          milestones: [
            {
              key: "milestone_completion:hidden",
              value: null,
              n: 0,
              unit: "percent",
              weak_signal: true,
              meta: { milestone: "Hidden", label: "0/0 issues", hidden: true },
            },
          ],
          scope_change: {
            key: "scope_change",
            value: null,
            as_of: "2026-12-10T12:00:00+00:00",
            n: 0,
            unit: "percent",
            weak_signal: true,
            meta: { status: "unknown" },
          },
          throughput_fallback: {
            metric: {
              key: "throughput_per_week",
              value: 1.5,
              as_of: "2026-12-10T12:00:00+00:00",
              n: 8,
              unit: "prs/week",
              weak_signal: false,
            },
            reason: "No milestones found; showing weekly throughput instead.",
          },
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
    expect(
      screen.getByText(
        "No milestones found; showing weekly throughput instead.",
      ),
    ).toBeVisible();
    expect(screen.getByTestId("scope-change-unknown")).toHaveTextContent(
      "Unknown",
    );
    expect(screen.queryByTestId("milestone-percent")).not.toBeInTheDocument();
    expect(screen.getByText(/1.5\s+prs\/week/)).toBeVisible();
    expect(screen.queryByText(/0\/0|NaN|0%/)).not.toBeInTheDocument();
  });

  it("keeps valid zero-percent milestones and hides unused ones", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: {
          as_of: "2026-12-10T12:00:00+00:00",
          weeks: 4,
          series,
          has_milestones: true,
          milestones: [
            {
              key: "milestone_completion:valid",
              value: 0,
              n: 1,
              unit: "percent",
              weak_signal: true,
              meta: {
                milestone: "Active",
                label: "0/1 issues",
                percent: 0,
                hidden: false,
              },
            },
            {
              key: "milestone_completion:unused",
              value: 0,
              n: 0,
              unit: "percent",
              weak_signal: true,
              meta: {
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
            n: 1,
            unit: "percent",
            meta: { status: "ok" },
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

  it("keeps all-zero weeks and a long ISO label readable", async () => {
    const zeroSeries = series.map((week, index) => ({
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
            n: 0,
            unit: "percent",
            meta: { status: "unknown" },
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
