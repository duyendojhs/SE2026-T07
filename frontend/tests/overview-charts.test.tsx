import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FlowSection, QualitySection } from "@/features/dashboard/Charts";
import type { DashboardAnalytics } from "@/shared/api/types";

const week = (
  start: string,
  merged: number,
  median: number | null,
  n: number,
) => ({
  week_start: start,
  week_end: start,
  prs_merged: merged,
  issues_opened: 1,
  issues_closed: 2,
  first_review_median_hours: median,
  first_review_n: n,
});

const ANALYTICS: DashboardAnalytics = {
  weeks: 4,
  window_start: "",
  window_end: "",
  weekly: [
    week("2026-12-03T12:00:00+00:00", 3, 5, 4),
    week("2026-12-10T12:00:00+00:00", 4, null, 0),
  ],
  totals: { prs_merged: 7, issues_opened: 2, issues_closed: 4 },
  first_review_target_hours: null,
  cycle_time: {
    n: 7,
    weak_signal: false,
    p50_hours: 10,
    p75_hours: 20,
    p90_hours: 30,
    open_n: 2,
    paired_n: 6,
    first_review_wait_p50_hours: 4,
    review_to_merge_p50_hours: 3,
  },
  pr_sizes: {
    n: 6,
    unknown_n: 1,
    threshold_lines: 400,
    buckets: [
      { key: "under_100", count: 3 },
      { key: "from_100_to_399", count: 2 },
      { key: "from_400", count: 1 },
    ],
  },
  open_age: {
    stale_after_days: 14,
    prs: { under_7: 1, from_7_to_14: 1, over_14: 0 },
    issues: { under_7: 2, from_7_to_14: 0, over_14: 1 },
  },
  findings_by_rule: [
    { rule_id: "wip_limit", severity: "high", count: 2 },
    { rule_id: "stale_pr", severity: "warning", count: 1 },
  ],
};

const chart = (name: string) => within(screen.getByRole("figure", { name }));

describe("overview flow charts", () => {
  it("labels weeks by their first day and asks without an agreement", () => {
    render(<FlowSection analytics={ANALYTICS} />);
    const weekly = chart(
      "How many pull requests and issues did we finish each week?",
    );
    expect(weekly.getByRole("table")).toHaveTextContent("Dec 3");
    const review = chart("How long do pull requests wait for a first review?");
    expect(review.getByRole("table")).toHaveTextContent("no data");
    expect(review.queryByTestId("target-line")).toBeNull();
  });

  it("draws the target only when the team agreed on one", () => {
    render(
      <FlowSection
        analytics={{ ...ANALYTICS, first_review_target_hours: 24 }}
      />,
    );
    const review = chart(
      "Are we meeting our first-review agreement of 24 hours?",
    );
    expect(review.getByTestId("target-line")).toBeInTheDocument();
    expect(review.getByText("Agreement: 24 h")).toBeInTheDocument();
  });

  it("does not present the two phase medians as a sum", () => {
    render(<FlowSection analytics={ANALYTICS} />);
    const waits = chart("Where do pull requests wait?");
    expect(waits.getByText(/do not add up/)).toBeInTheDocument();
    expect(waits.getByText("P90 30 h")).toBeInTheDocument();
    expect(screen.getByText(/Merged in these weeks: 7/)).toHaveTextContent(
      "Still open: 2.",
    );
  });
});

describe("overview quality charts", () => {
  it("links each kind of finding to its filter, in plain words", () => {
    render(<QualitySection analytics={ANALYTICS} />);
    const links = chart("Which findings do we have most?").getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/findings?rule=wip_limit",
      "/findings?rule=stale_pr",
    ]);
    expect(links[0].textContent).not.toContain("wip_limit");
    expect(links[0]).toHaveTextContent(/High/);
  });

  it("names the size limit and the age groups from the answer", () => {
    render(<QualitySection analytics={ANALYTICS} />);
    const size = chart("How large are the merged pull requests?");
    expect(size.getByRole("table")).toHaveTextContent("400 lines or more");
    expect(size.getByText("Size not recorded: 1")).toBeInTheDocument();
    expect(
      chart("Is open work getting old?").getByRole("table"),
    ).toHaveTextContent("14 days or more");
  });

  it("explains empty data and leaves out what the answer does not have", () => {
    const { rerender } = render(
      <QualitySection
        analytics={{
          ...ANALYTICS,
          findings_by_rule: [],
          pr_sizes: { ...ANALYTICS.pr_sizes!, buckets: [] },
          open_age: undefined,
        }}
      />,
    );
    expect(screen.getByText("No findings now")).toBeInTheDocument();
    expect(screen.getByText("No recorded sizes yet")).toBeInTheDocument();
    expect(screen.queryByText("Is open work getting old?")).toBeNull();
    rerender(
      <QualitySection analytics={{ ...ANALYTICS, pr_sizes: undefined }} />,
    );
    expect(
      screen.queryByText("How large are the merged pull requests?"),
    ).toBeNull();
  });
});

describe("overview chart review points", () => {
  const phases = (paired_n: number): DashboardAnalytics => ({
    ...ANALYTICS,
    cycle_time: {
      ...ANALYTICS.cycle_time!,
      n: 90,
      paired_n,
      ...(paired_n === 0
        ? {
            first_review_wait_p50_hours: null,
            review_to_merge_p50_hours: null,
          }
        : {}),
    },
  });

  it("marks phases that rest on few reviewed pull requests", () => {
    const { rerender } = render(<FlowSection analytics={phases(2)} />);
    expect(
      screen.getByText(/The two phases rest on only 2 pull requests/),
    ).toBeInTheDocument();
    rerender(<FlowSection analytics={phases(1)} />);
    expect(screen.getByText(/rest on only 1 pull request\./)).toBeVisible();
    rerender(<FlowSection analytics={phases(0)} />);
    expect(
      screen.getByText(/the two phases have no figures/),
    ).toBeInTheDocument();
    rerender(<FlowSection analytics={phases(6)} />);
    expect(screen.queryByText(/two phases/)).toBeNull();
  });

  it("warns once when the whole set of pull requests is small too", () => {
    const small = phases(2);
    render(
      <FlowSection
        analytics={{
          ...small,
          cycle_time: { ...small.cycle_time!, n: 2 },
        }}
      />,
    );
    expect(
      chart("Where do pull requests wait?").getByText(/Small sample \(n = 2\)/),
    ).toBeVisible();
    expect(
      screen
        .getByText(/rest on only 2 pull requests/)
        .closest("section")!
        .textContent!.match(/Small sample/g),
    ).toHaveLength(1);
  });

  it("does not let two age groups name the same day", () => {
    render(<QualitySection analytics={ANALYTICS} />);
    const table = chart("Is open work getting old?").getByRole("table");
    expect(table).toHaveTextContent("7 to 13 days");
    expect(table).toHaveTextContent("14 days or more");
  });

  it.each([
    ["critical", "bg-[var(--danger)]"],
    ["high", "bg-[var(--danger)]"],
    ["medium", "bg-[var(--warning)]"],
    ["warning", "bg-[var(--warning)]"],
  ])("colours a %s finding", (severity, colour) => {
    render(
      <QualitySection
        analytics={{
          ...ANALYTICS,
          findings_by_rule: [{ rule_id: "wip_limit", severity, count: 1 }],
        }}
      />,
    );
    expect(screen.getByTestId("rank-bar")).toHaveClass(colour);
  });
});
