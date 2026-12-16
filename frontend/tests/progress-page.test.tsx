import { render, screen, waitFor } from "@testing-library/react";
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
    expect(screen.queryByText("Empty")).not.toBeInTheDocument();
    expect(screen.getByText("2026-11-16")).toBeVisible();
    expect(screen.getByText("2026-12-07")).toBeVisible();
    expect(
      screen.getByText("Last 4 weeks (issues and merged PRs)"),
    ).toBeVisible();
    expect(screen.getByText("Scope change")).toBeVisible();
    expect(screen.getByText("12.5")).toBeVisible();
  });

  it("shows the no-milestone note and unknown scope change without timestamps", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/progress": () => ({
        body: {
          as_of: "2026-12-10T12:00:00+00:00",
          weeks: 4,
          series,
          has_milestones: false,
          milestones: [],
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
      expect(screen.getByTestId("no-milestones")).toHaveTextContent(
        "No milestones found; showing weekly throughput instead.",
      ),
    );
    expect(screen.getByTestId("scope-change-unknown")).toHaveTextContent(
      "Unknown",
    );
    expect(screen.queryByTestId("milestone-percent")).not.toBeInTheDocument();
    expect(screen.getByText(/1.5\s+prs\/week/)).toBeVisible();
  });
});
