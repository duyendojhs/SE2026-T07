import { describe, expect, it } from "vitest";
import type { ProgressPayload, ProgressWeek } from "@/shared/api/types";
import { buildRepoReplay, REPLAY_WEEKS } from "@/features/progress/replay";

const start = Date.UTC(2026, 11, 3, 12);
const timestamp = (index: number) =>
  `${new Date(start + index * 604800000).toISOString().slice(0, 19)}.123456+00:00`;

function week(index: number, activity = index): ProgressWeek {
  return {
    week_start: timestamp(index),
    week_end: timestamp(index + 1),
    issues_opened: activity,
    issues_closed: activity + 1,
    prs_merged: activity + 2,
  };
}

function payload(series: ProgressWeek[]): ProgressPayload {
  const asOf = series.at(-1)?.week_end ?? timestamp(4);
  return {
    as_of: asOf,
    weeks: 4,
    series,
    milestones: [],
    has_milestones: false,
    scope_change: {
      key: "scope_change",
      value: null,
      as_of: asOf,
      n: 0,
      unit: "issues",
    },
    throughput_fallback: null,
  };
}

const history = payload([0, 1, 2, 3].map((index) => week(index)));
const current = payload([4, 5, 6, 7].map((index) => week(index)));

describe("buildRepoReplay", () => {
  it("keeps eight ordered UTC weeks across a year boundary", () => {
    const result = buildRepoReplay(history, current);
    expect(REPLAY_WEEKS).toBe(8);
    expect(result?.weeks.map((item) => item.weekStart)).toEqual([
      ...history.series.map((item) => item.week_start),
      ...current.series.map((item) => item.week_start),
    ]);
    expect(result?.weeks.at(-1)?.weekEnd).toBe(timestamp(8));
  });

  it.each([
    ["missing history", [null, current]],
    ["short history", [payload(history.series.slice(1)), current]],
    ["short current", [history, payload(current.series.slice(1))]],
    ["extra current week", [history, payload([...current.series, week(8)])]],
    ["out of order", [payload([...history.series].reverse()), current]],
    ["overlap", [payload([1, 2, 3, 4].map((index) => week(index))), current]],
    ["gap", [payload([-1, 0, 1, 2].map((index) => week(index))), current]],
  ] as const)("rejects %s instead of repairing it", (_label, windows) => {
    expect(buildRepoReplay(windows[0], windows[1])).toBeNull();
  });

  it.each<Partial<ProgressWeek>>([
    { week_start: "2026-02-30T12:00:00.123456+00:00" },
    { week_start: timestamp(0).slice(0, 10) },
    { week_start: timestamp(0).replace("+00:00", "+24:00") },
    { week_end: timestamp(1).replace("123456", "123455") },
    { week_start: timestamp(1) },
    { issues_opened: -1 },
    { issues_closed: 0.5 },
    { prs_merged: undefined },
  ])("rejects malformed or duplicate week data: %j", (change) => {
    const series = [
      { ...history.series[0], ...change },
      ...history.series.slice(1),
    ];
    expect(buildRepoReplay(payload(series), current)).toBeNull();
  });

  it("retains zero counts and projects only allowed fields", () => {
    const zero = (item: ProgressWeek) => ({
      ...item,
      issues_opened: 0,
      issues_closed: 0,
      prs_merged: 0,
      body: "not replay metadata",
    });
    const result = buildRepoReplay(
      payload(history.series.map(zero)),
      payload(current.series.map(zero)),
    );
    expect(result?.weeks).toHaveLength(8);
    expect(result?.weeks[0]).toEqual({
      weekStart: timestamp(0),
      weekEnd: timestamp(1),
      issuesOpened: 0,
      issuesClosed: 0,
      prsMerged: 0,
    });
  });
});
