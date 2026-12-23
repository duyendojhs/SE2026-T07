import type { ProgressPayload, ProgressWeek } from "@/shared/api/types";

export const REPLAY_WEEKS = 8;
const WEEK_MS = 7 * 24 * 60 * 60 * 1_000;
const TIMESTAMP =
  /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})$/;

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

function instant(value: unknown) {
  if (typeof value !== "string") return null;
  const match = TIMESTAMP.exec(value);
  if (!match || match[0] !== value) return null;
  const [, whole, fraction = "", zone] = match;
  const local = new Date(`${whole}Z`);
  const utc = Date.parse(`${whole}${zone}`);
  if (
    !Number.isFinite(utc) ||
    !Number.isFinite(local.getTime()) ||
    local.toISOString().slice(0, 19) !== whole
  ) {
    return null;
  }
  // Compare fractional seconds separately so Date cannot round the boundary.
  return { utc, fraction: fraction.replace(/0+$/, "") };
}

function sameInstant(
  first: ReturnType<typeof instant>,
  second: ReturnType<typeof instant>,
) {
  return (
    first &&
    second &&
    first.utc === second.utc &&
    first.fraction === second.fraction
  );
}

function validPayload(payload: ProgressPayload): boolean {
  return (
    payload.weeks === 4 &&
    Array.isArray(payload.series) &&
    payload.series.length === 4 &&
    payload.series.every((week, index) => {
      const start = instant(week?.week_start);
      const end = instant(week?.week_end);
      return (
        start &&
        end &&
        end.utc - start.utc === WEEK_MS &&
        start.fraction === end.fraction &&
        [week.issues_opened, week.issues_closed, week.prs_merged].every(
          (count) => Number.isSafeInteger(count) && count >= 0,
        ) &&
        (index === 0 ||
          sameInstant(instant(payload.series[index - 1]?.week_end), start))
      );
    }) &&
    Boolean(
      sameInstant(instant(payload.series[3]?.week_end), instant(payload.as_of)),
    )
  );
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

/** Return the exact API boundary only when the current four-week response is valid. */
export function replayBoundary(current: ProgressPayload): string | null {
  return validPayload(current) ? current.series[0].week_start : null;
}

/** Build a replay only from two complete, adjacent four-week Progress responses. */
export function buildRepoReplay(
  historical: ProgressPayload | null,
  current: ProgressPayload,
): RepoReplay | null {
  if (!historical || !validPayload(historical) || !validPayload(current)) {
    return null;
  }
  if (
    !sameInstant(
      instant(historical.series[3].week_end),
      instant(current.series[0].week_start),
    )
  ) {
    return null;
  }

  const weeks = [...historical.series, ...current.series].map(toReplayWeek);
  return {
    asOf: current.as_of,
    weeks,
    maxActivity: Math.max(
      0,
      ...weeks.flatMap((week) => [
        week.issuesOpened,
        week.issuesClosed,
        week.prsMerged,
      ]),
    ),
  };
}
