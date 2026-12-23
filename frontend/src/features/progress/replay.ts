import type { ProgressPayload, ProgressWeek } from "@/shared/api/types";

export const REPLAY_WEEKS = 8;

export interface ReplayWeek {
  weekStart: string;
  weekEnd: string;
  issuesOpened: number;
  issuesClosed: number;
  prsMerged: number;
}

export interface RepoReplay {
  asOf: string;
  weeks: ReplayWeek[];
  maxActivity: number;
}

function toReplayWeek(week: ProgressWeek): ReplayWeek {
  return {
    weekStart: week.week_start,
    weekEnd: week.week_end,
    issuesOpened: week.issues_opened,
    issuesClosed: week.issues_closed,
    prsMerged: week.prs_merged,
  };
}

function activityFor(week: ReplayWeek): number {
  return Math.max(week.issuesOpened, week.issuesClosed, week.prsMerged);
}

/** Build the replay window from one or more metadata-only progress snapshots. */
export function buildRepoReplay(payloads: ProgressPayload[]): RepoReplay {
  const byWeek = new Map<string, ReplayWeek>();
  for (const payload of payloads) {
    for (const week of payload.series) {
      byWeek.set(week.week_start, toReplayWeek(week));
    }
  }
  const weeks = [...byWeek.values()]
    .sort((left, right) => left.weekStart.localeCompare(right.weekStart))
    .slice(-REPLAY_WEEKS);
  const asOf = payloads.at(-1)?.as_of ?? "";

  return {
    asOf,
    weeks,
    maxActivity: Math.max(0, ...weeks.map(activityFor)),
  };
}
