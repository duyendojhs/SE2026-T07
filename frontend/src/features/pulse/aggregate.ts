import type { PulseQuestionKey } from "@/shared/api/types";

export const PULSE_QUESTION_KEYS: readonly PulseQuestionKey[] = [
  "satisfaction",
  "learning",
  "support",
] as const;

export const PULSE_AGGREGATE_MIN_N = 3;
export const PULSE_SMALL_SAMPLE_MAX_N = 5;
export const PULSE_TREND_WEEKS = 6;

export interface PulseQuestionMeta {
  key: PulseQuestionKey;
  title: string;
  prompt: string;
}

export const PULSE_QUESTIONS: readonly PulseQuestionMeta[] = [
  {
    key: "satisfaction",
    title: "Overall satisfaction",
    prompt: "How satisfied are you with how the team is working this week?",
  },
  {
    key: "learning",
    title: "Learning & growth",
    prompt: "How much are you learning from your work and teammates this week?",
  },
  {
    key: "support",
    title: "Support & collaboration",
    prompt: "How well supported do you feel by your teammates this week?",
  },
] as const;

export interface PulseScaleOption {
  value: 1 | 2 | 3 | 4 | 5;
  label: string;
  shortLabel: string;
}

export const PULSE_SCALE_OPTIONS: readonly PulseScaleOption[] = [
  { value: 1, label: "1 — Very low", shortLabel: "Very low" },
  { value: 2, label: "2 — Low", shortLabel: "Low" },
  { value: 3, label: "3 — Neutral", shortLabel: "Neutral" },
  { value: 4, label: "4 — High", shortLabel: "High" },
  { value: 5, label: "5 — Very high", shortLabel: "Very high" },
] as const;

export interface EvaluatedQuestionAggregate {
  key: PulseQuestionKey;
  mean: number | null;
  suppressed: boolean;
}

export type EvaluatedPulseAggregate =
  | { status: "empty"; weekStart: string }
  | { status: "suppressed"; weekStart: string; belowFloor: boolean }
  | { status: "invalid"; reason: string }
  | {
      status: "ready";
      weekStart: string;
      respondents: number;
      isSmallSample: boolean;
      questions: Record<PulseQuestionKey, EvaluatedQuestionAggregate>;
    };

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function isValidIsoDate(value: unknown): value is string {
  if (typeof value !== "string") return false;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return false;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  return (
    parsed.getUTCFullYear() === year &&
    parsed.getUTCMonth() === month - 1 &&
    parsed.getUTCDate() === day
  );
}

/**
 * Validates and normalizes `GET /api/v1/tenants/{slug}/pulse/aggregate` with
 * fail-closed privacy rules:
 * - Never exposes exact counts of 1 or 2: ADR-011 has the server send
 *   `respondents: null` below the floor, and legacy numeric payloads of 1-2
 *   are still rendered as suppressed without showing the count.
 * - Never exposes any average when `suppressed === true` or `respondents < 3`.
 * - Rejects malformed, non-finite, out-of-range, or contradictory payloads.
 * - Drops unknown extra properties so forbidden fields can never render.
 */
export function evaluatePulseAggregate(raw: unknown): EvaluatedPulseAggregate {
  if (!isPlainObject(raw)) {
    return {
      status: "invalid",
      reason: "Aggregate response format was unexpected.",
    };
  }

  const weekStart = raw.week_start;
  if (!isValidIsoDate(weekStart)) {
    return {
      status: "invalid",
      reason: "Server week date was missing or invalid.",
    };
  }

  const aggregateSuppressed = raw.suppressed;
  if (typeof aggregateSuppressed !== "boolean") {
    return {
      status: "invalid",
      reason: "Suppression status was missing or invalid.",
    };
  }

  const respondents = raw.respondents;
  // ADR-011: below the floor the server withholds the count as `null`.
  const countIsValid =
    respondents === null ||
    (typeof respondents === "number" &&
      Number.isSafeInteger(respondents) &&
      respondents >= 0);
  if (!countIsValid) {
    return {
      status: "invalid",
      reason: "Respondent count was missing or invalid.",
    };
  }

  // Contradiction: backend claims unsuppressed while below the floor of 3.
  if (
    respondents !== null &&
    respondents < PULSE_AGGREGATE_MIN_N &&
    !aggregateSuppressed
  ) {
    return {
      status: "invalid",
      reason: "Aggregate payload contradicted the minimum reporting threshold.",
    };
  }

  const rawQuestions = raw.questions;
  if (!isPlainObject(rawQuestions)) {
    return {
      status: "invalid",
      reason: "Question aggregate breakdown was missing or invalid.",
    };
  }

  const parsedQuestions: Partial<
    Record<PulseQuestionKey, EvaluatedQuestionAggregate>
  > = {};

  for (const key of PULSE_QUESTION_KEYS) {
    const entry = rawQuestions[key];
    if (!isPlainObject(entry)) {
      return {
        status: "invalid",
        reason: `Question aggregate "${key}" was missing or invalid.`,
      };
    }

    const qSuppressed = entry.suppressed;
    if (typeof qSuppressed !== "boolean") {
      return {
        status: "invalid",
        reason: `Suppression flag for "${key}" was missing or invalid.`,
      };
    }

    const rawMean = entry.mean;
    if (rawMean !== null) {
      if (
        typeof rawMean !== "number" ||
        !Number.isFinite(rawMean) ||
        rawMean < 1 ||
        rawMean > 5
      ) {
        return {
          status: "invalid",
          reason: `Aggregate mean for "${key}" was out of range.`,
        };
      }
    }

    // Fail closed at the question level: never expose a mean when suppressed.
    if (aggregateSuppressed || qSuppressed || rawMean === null) {
      parsedQuestions[key] = { key, mean: null, suppressed: true };
    } else {
      parsedQuestions[key] = { key, mean: rawMean, suppressed: false };
    }
  }

  if (aggregateSuppressed) {
    if (respondents === 0) {
      return { status: "empty", weekStart };
    }
    return {
      status: "suppressed",
      weekStart,
      // `null` means 1-2 respondents: below the floor, count withheld.
      belowFloor: respondents === null || respondents < PULSE_AGGREGATE_MIN_N,
    };
  }

  // An unsuppressed payload must carry a concrete count at or above the floor.
  if (respondents === null) {
    return {
      status: "invalid",
      reason: "Aggregate payload contradicted the minimum reporting threshold.",
    };
  }

  return {
    status: "ready",
    weekStart,
    respondents,
    isSmallSample: respondents <= PULSE_SMALL_SAMPLE_MAX_N,
    questions: parsedQuestions as Record<
      PulseQuestionKey,
      EvaluatedQuestionAggregate
    >,
  };
}

export function formatPulseMean(value: number): string {
  return value.toFixed(2);
}

export function formatHours(value: number): string {
  return `${value.toFixed(1)} h`;
}

export function formatWeekShortLabel(isoDate: string): string {
  if (!isValidIsoDate(isoDate)) return isoDate;
  const [year, month, day] = isoDate.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  return date.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

/** Shifts a valid YYYY-MM-DD date by `days` in UTC. */
export function shiftIsoDate(isoDate: string, days: number): string {
  if (!isValidIsoDate(isoDate)) return isoDate;
  const [year, month, day] = isoDate.split("-").map(Number);
  const shifted = new Date(Date.UTC(year, month - 1, day + days));
  const y = shifted.getUTCFullYear();
  const m = String(shifted.getUTCMonth() + 1).padStart(2, "0");
  const d = String(shifted.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

/** Returns `totalWeeks` Monday ISO dates oldest-to-newest ending at `currentWeekStart`. */
export function buildPriorWeekStarts(
  currentWeekStart: string,
  totalWeeks = PULSE_TREND_WEEKS,
): string[] {
  if (!isValidIsoDate(currentWeekStart) || totalWeeks <= 0) return [];
  const weeks: string[] = [];
  for (let offset = totalWeeks - 1; offset >= 0; offset -= 1) {
    weeks.push(shiftIsoDate(currentWeekStart, -7 * offset));
  }
  return weeks;
}

export interface PulseTrendWeekInput {
  weekStart: string;
  raw?: unknown;
  failed?: boolean;
}

export type PulseTrendWeekStatus =
  "ready" | "suppressed" | "empty" | "unavailable" | "invalid";

export interface PulseTrendWeek {
  weekStart: string;
  label: string;
  status: PulseTrendWeekStatus;
  /** Present only when `status === "ready"` (n >= 3). Never populated below 3. */
  respondents: number | null;
  isSmallSample: boolean;
  gapReason: string | null;
  /** Ratings on 1–5 scale when ready, or null (gap, never zero) otherwise. */
  means: Record<PulseQuestionKey, number | null>;
}

const NULL_MEANS: Record<PulseQuestionKey, number | null> = {
  satisfaction: null,
  learning: null,
  support: null,
};

/**
 * Normalizes weekly pulse aggregates for the trend chart with strict
 * k-anonymity: suppressed, empty, unavailable, mismatched, and invalid weeks
 * always become `null` gaps and never carry respondent counts below 3.
 */
export function buildPulseTrendWeeks(
  inputs: readonly PulseTrendWeekInput[],
): PulseTrendWeek[] {
  const seen = new Set<string>();
  const unique = inputs.filter((item) => {
    if (!isValidIsoDate(item.weekStart) || seen.has(item.weekStart)) {
      return false;
    }
    seen.add(item.weekStart);
    return true;
  });

  unique.sort((a, b) => a.weekStart.localeCompare(b.weekStart));

  return unique.map((item) => {
    const label = formatWeekShortLabel(item.weekStart);
    if (item.failed || item.raw === undefined) {
      return {
        weekStart: item.weekStart,
        label,
        status: "unavailable",
        respondents: null,
        isSmallSample: false,
        gapReason: "Data unavailable for this week",
        means: { ...NULL_MEANS },
      };
    }

    const evaluated = evaluatePulseAggregate(item.raw);
    if (evaluated.status === "invalid") {
      return {
        weekStart: item.weekStart,
        label,
        status: "invalid",
        respondents: null,
        isSmallSample: false,
        gapReason: "Hidden because privacy or format checks failed",
        means: { ...NULL_MEANS },
      };
    }

    // Never duplicate another week's response when a server ignores `week_start`.
    if (evaluated.weekStart !== item.weekStart) {
      return {
        weekStart: item.weekStart,
        label,
        status: "unavailable",
        respondents: null,
        isSmallSample: false,
        gapReason: "No separate data returned for this week",
        means: { ...NULL_MEANS },
      };
    }

    if (evaluated.status === "empty") {
      return {
        weekStart: item.weekStart,
        label,
        status: "empty",
        respondents: null,
        isSmallSample: false,
        gapReason: "No responses yet",
        means: { ...NULL_MEANS },
      };
    }

    if (evaluated.status === "suppressed") {
      return {
        weekStart: item.weekStart,
        label,
        status: "suppressed",
        respondents: null,
        isSmallSample: false,
        gapReason: evaluated.belowFloor
          ? `Hidden for privacy (fewer than ${PULSE_AGGREGATE_MIN_N} responses)`
          : "Hidden for privacy",
        means: { ...NULL_MEANS },
      };
    }

    return {
      weekStart: item.weekStart,
      label,
      status: "ready",
      respondents: evaluated.respondents,
      isSmallSample: evaluated.isSmallSample,
      gapReason: null,
      means: {
        satisfaction: evaluated.questions.satisfaction.suppressed
          ? null
          : evaluated.questions.satisfaction.mean,
        learning: evaluated.questions.learning.suppressed
          ? null
          : evaluated.questions.learning.mean,
        support: evaluated.questions.support.suppressed
          ? null
          : evaluated.questions.support.mean,
      },
    };
  });
}

/** The survey scale starts at 1, so 1 is 0/100 and 5 is 100/100. */
export function surveyMeanToHundred(mean: number): number {
  return Math.round(Math.min(100, Math.max(0, ((mean - 1) / 4) * 100)));
}

export function scoreToHundred(score: number): number {
  return Math.round(Math.min(100, Math.max(0, score * 100)));
}

export interface ReferenceSourceInfo {
  kind: "agreement" | "baseline" | "other";
  shortLabel: string;
  badgeText: string;
}

/** Describes the cycle-time reference without turning a baseline into a target. */
export function describeReferenceSource(source: string): ReferenceSourceInfo {
  if (source === "agreement") {
    return {
      kind: "agreement",
      shortLabel: "team agreement",
      badgeText: "Compared with team agreement",
    };
  }
  if (source === "baseline_6w") {
    return {
      kind: "baseline",
      shortLabel: "6-week baseline",
      badgeText: "6-week baseline",
    };
  }
  return {
    kind: "other",
    shortLabel: "recent reference",
    badgeText: "Recent reference",
  };
}

export function describeCyclePace(
  medianHours: number,
  referenceHours: number,
  source: string,
): string {
  const ref = describeReferenceSource(source);
  if (!Number.isFinite(referenceHours) || referenceHours <= 0) {
    return `Median PR cycle time is ${formatHours(medianHours)}.`;
  }
  const deltaPct = Math.round(
    ((medianHours - referenceHours) / referenceHours) * 100,
  );
  if (Math.abs(deltaPct) < 3) {
    return `Close to the ${ref.shortLabel}.`;
  }
  if (deltaPct < 0) {
    return `About ${Math.abs(deltaPct)}% faster than the ${ref.shortLabel}.`;
  }
  return `About ${deltaPct}% slower than the ${ref.shortLabel}.`;
}
