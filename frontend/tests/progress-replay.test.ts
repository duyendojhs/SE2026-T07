import { describe, expect, it } from "vitest";
import type { ProgressPayload, ProgressWeek } from "@/shared/api/types";
import { buildRepoReplay, REPLAY_WEEKS } from "@/features/progress/replay";

const AS_OF = "2026-12-10T12:00:00+00:00";

function week(index: number, activity = index): ProgressWeek {
  return {
    week_start: `2026-10-${String(12 + index).padStart(2, "0")}T12:00:00+00:00`,
    week_end: `2026-10-${String(19 + index).padStart(2, "0")}T12:00:00+00:00`,
    issues_opened: activity,
    issues_closed: activity + 1,
    prs_merged: activity + 2,
  };
}

function payload(series: ProgressWeek[]): ProgressPayload {
  return {
    as_of: AS_OF,
    weeks: series.length,
    series,
    milestones: [],
    has_milestones: false,
    scope_change: {
      key: "scope_change",
      value: null,
      as_of: AS_OF,
      n: 0,
      unit: "issues",
    },
    throughput_fallback: null,
  };
}

describe("buildRepoReplay", () => {
  it("merges progress snapshots into the latest eight weeks in chronological order", () => {
    const result = buildRepoReplay([
      payload([week(0), week(1), week(2), week(3)]),
      payload([week(4), week(5), week(6), week(7)]),
      payload([week(7), week(8), week(9)]),
    ]);

    expect(REPLAY_WEEKS).toBe(8);
    expect(result.asOf).toBe(AS_OF);
    expect(result.weeks).toHaveLength(8);
    expect(result.weeks[0]).toEqual({
      weekStart: "2026-10-14T12:00:00+00:00",
      weekEnd: "2026-10-21T12:00:00+00:00",
      issuesOpened: 2,
      issuesClosed: 3,
      prsMerged: 4,
    });
    expect(result.weeks[7].weekStart).toBe("2026-10-21T12:00:00+00:00");
    expect(result.weeks[7].prsMerged).toBe(11);
    expect(result.maxActivity).toBe(11);
  });

  it("keeps shorter and empty series usable without inventing activity", () => {
    expect(buildRepoReplay([payload([week(0, 0), week(1, 0)])]).weeks).toEqual([
      {
        weekStart: "2026-10-12T12:00:00+00:00",
        weekEnd: "2026-10-19T12:00:00+00:00",
        issuesOpened: 0,
        issuesClosed: 1,
        prsMerged: 2,
      },
      {
        weekStart: "2026-10-13T12:00:00+00:00",
        weekEnd: "2026-10-20T12:00:00+00:00",
        issuesOpened: 0,
        issuesClosed: 1,
        prsMerged: 2,
      },
    ]);
    expect(buildRepoReplay([payload([])])).toEqual({
      asOf: AS_OF,
      weeks: [],
      maxActivity: 0,
    });
  });

  it("copies only the allowlisted progress metadata fields", () => {
    const source = {
      ...week(0, 3),
      body: "source code must never be read",
      diff: "patch must never be read",
    } as ProgressWeek & { body: string; diff: string };

    expect(buildRepoReplay([payload([source])]).weeks[0]).toEqual({
      weekStart: source.week_start,
      weekEnd: source.week_end,
      issuesOpened: 3,
      issuesClosed: 4,
      prsMerged: 5,
    });
    expect(JSON.stringify(buildRepoReplay([payload([source])]))).not.toContain(
      "source code",
    );
    expect(JSON.stringify(buildRepoReplay([payload([source])]))).not.toContain(
      "patch",
    );
  });
});