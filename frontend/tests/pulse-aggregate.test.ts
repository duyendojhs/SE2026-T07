import { describe, expect, it } from "vitest";
import {
  buildPriorWeekStarts,
  buildPulseTrendWeeks,
  describeCyclePace,
  describeReferenceSource,
  evaluatePulseAggregate,
  formatPulseMean,
  scoreToHundred,
  shiftIsoDate,
  surveyMeanToHundred,
} from "@/features/pulse/aggregate";

function makeQuestions(
  mean: number | null,
  suppressed = false,
): Record<string, { mean: number | null; suppressed: boolean }> {
  return {
    satisfaction: { mean, suppressed },
    learning: { mean, suppressed },
    support: { mean, suppressed },
  };
}

describe("pulse aggregate privacy evaluation", () => {
  it("handles n=0 as empty and n=1,2 as suppressed without exposing exact counts", () => {
    const empty = evaluatePulseAggregate({
      week_start: "2026-12-21",
      respondents: 0,
      suppressed: true,
      questions: makeQuestions(null, true),
    });
    expect(empty).toEqual({ status: "empty", weekStart: "2026-12-21" });

    for (const count of [1, 2]) {
      const result = evaluatePulseAggregate({
        week_start: "2026-12-21",
        respondents: count,
        suppressed: true,
        questions: makeQuestions(null, true),
      });
      expect(result).toEqual({
        status: "suppressed",
        weekStart: "2026-12-21",
        belowFloor: true,
      });
      expect("respondents" in result).toBe(false);
      expect("questions" in result).toBe(false);
    }
  });

  it("treats respondents=null below the floor as suppressed with count withheld", () => {
    const result = evaluatePulseAggregate({
      week_start: "2026-12-21",
      respondents: null,
      suppressed: true,
      questions: makeQuestions(null, true),
    });
    expect(result).toEqual({
      status: "suppressed",
      weekStart: "2026-12-21",
      belowFloor: true,
    });
    expect("respondents" in result).toBe(false);

    const unsuppressedNull = evaluatePulseAggregate({
      week_start: "2026-12-21",
      respondents: null,
      suppressed: false,
      questions: makeQuestions(4.0, false),
    });
    expect(unsuppressedNull.status).toBe("invalid");

    const missingCount = evaluatePulseAggregate({
      week_start: "2026-12-21",
      suppressed: true,
      questions: makeQuestions(null, true),
    });
    expect(missingCount.status).toBe("invalid");
  });

  it("exposes exact counts for n>=3 and marks 3..5 as small sample", () => {
    const atFloor = evaluatePulseAggregate({
      week_start: "2026-12-21",
      respondents: 3,
      suppressed: false,
      questions: {
        satisfaction: { mean: 4.0, suppressed: false },
        learning: { mean: 3.333, suppressed: false },
        support: { mean: 4.5, suppressed: false },
      },
    });
    expect(atFloor.status).toBe("ready");
    if (atFloor.status === "ready") {
      expect(atFloor.respondents).toBe(3);
      expect(atFloor.isSmallSample).toBe(true);
      expect(atFloor.questions.learning.mean).toBe(3.333);
      expect(formatPulseMean(atFloor.questions.learning.mean!)).toBe("3.33");
    }

    const standard = evaluatePulseAggregate({
      week_start: "2026-12-21",
      respondents: 6,
      suppressed: false,
      questions: makeQuestions(4.2, false),
    });
    expect(standard.status).toBe("ready");
    if (standard.status === "ready") {
      expect(standard.respondents).toBe(6);
      expect(standard.isSmallSample).toBe(false);
    }
  });

  it("honors explicit server suppression even when n>=3 and hides per-question suppressed/null means", () => {
    const serverSuppressed = evaluatePulseAggregate({
      week_start: "2026-12-21",
      respondents: 4,
      suppressed: true,
      questions: makeQuestions(4.2, false),
    });
    expect(serverSuppressed).toEqual({
      status: "suppressed",
      weekStart: "2026-12-21",
      belowFloor: false,
    });

    const partial = evaluatePulseAggregate({
      week_start: "2026-12-21",
      respondents: 4,
      suppressed: false,
      questions: {
        satisfaction: { mean: 4.0, suppressed: false },
        learning: { mean: 3.5, suppressed: true },
        support: { mean: null, suppressed: false },
      },
    });
    expect(partial.status).toBe("ready");
    if (partial.status === "ready") {
      expect(partial.questions.satisfaction).toEqual({
        key: "satisfaction",
        mean: 4.0,
        suppressed: false,
      });
      expect(partial.questions.learning).toEqual({
        key: "learning",
        mean: null,
        suppressed: true,
      });
      expect(partial.questions.support).toEqual({
        key: "support",
        mean: null,
        suppressed: true,
      });
    }
  });

  it("fails closed on contradictory, malformed, out-of-range, and invalid-date payloads", () => {
    const badPayloads: unknown[] = [
      null,
      [],
      "invalid",
      {
        week_start: "2026-02-31",
        respondents: 3,
        suppressed: false,
        questions: makeQuestions(3, false),
      },
      {
        week_start: "2026-12-21",
        respondents: 2,
        suppressed: false,
        questions: makeQuestions(3.5, false),
      },
      {
        week_start: "2026-12-21",
        respondents: -1,
        suppressed: true,
        questions: makeQuestions(null, true),
      },
      {
        week_start: "2026-12-21",
        respondents: 2.5,
        suppressed: true,
        questions: makeQuestions(null, true),
      },
      {
        week_start: "2026-12-21",
        respondents: 3,
        suppressed: "no",
        questions: makeQuestions(3, false),
      },
      {
        week_start: "2026-12-21",
        respondents: 3,
        suppressed: false,
        questions: {
          satisfaction: { mean: 6, suppressed: false },
          learning: { mean: 3, suppressed: false },
          support: { mean: 3, suppressed: false },
        },
      },
      {
        week_start: "2026-12-21",
        respondents: 3,
        suppressed: false,
        questions: {
          satisfaction: { mean: Number.NaN, suppressed: false },
          learning: { mean: 3, suppressed: false },
          support: { mean: 3, suppressed: false },
        },
      },
      {
        week_start: "2026-12-21",
        respondents: 3,
        suppressed: false,
        questions: {
          satisfaction: { mean: 3, suppressed: false },
          learning: { mean: 3, suppressed: false },
        },
      },
    ];
    for (const payload of badPayloads) {
      expect(evaluatePulseAggregate(payload).status).toBe("invalid");
    }
  });

  it("drops unknown extra fields such as respondent_key or member arrays", () => {
    const result = evaluatePulseAggregate({
      week_start: "2026-12-21",
      respondents: 3,
      suppressed: false,
      respondent_key: "secret-hmac-key",
      individual_answers: [{ login: "alice", satisfaction: 1 }],
      questions: makeQuestions(4.0, false),
    });
    const serialized = JSON.stringify(result);
    expect(serialized).not.toContain("respondent_key");
    expect(serialized).not.toContain("secret-hmac-key");
    expect(serialized).not.toContain("alice");
  });
});

describe("pulse trend and comparison helpers", () => {
  it("computes prior week starts oldest-to-newest across month and year boundaries", () => {
    expect(shiftIsoDate("2027-01-04", -7)).toBe("2026-12-28");
    expect(buildPriorWeekStarts("2027-01-04", 4)).toEqual([
      "2026-12-14",
      "2026-12-21",
      "2026-12-28",
      "2027-01-04",
    ]);
    expect(buildPriorWeekStarts("invalid", 4)).toEqual([]);
  });

  it("turns suppressed, empty, failed, invalid, and mismatched weeks into null gaps without leaking counts below 3", () => {
    const weeks = buildPulseTrendWeeks([
      {
        weekStart: "2026-12-28",
        raw: {
          week_start: "2026-12-28",
          respondents: 4,
          suppressed: false,
          questions: {
            satisfaction: { mean: 4.2, suppressed: false },
            learning: { mean: 3.5, suppressed: true },
            support: { mean: 4.0, suppressed: false },
          },
        },
      },
      {
        weekStart: "2026-12-21",
        raw: {
          week_start: "2026-12-21",
          respondents: 2,
          suppressed: true,
          questions: makeQuestions(null, true),
        },
      },
      {
        weekStart: "2026-12-14",
        raw: {
          week_start: "2026-12-14",
          respondents: null,
          suppressed: true,
          questions: makeQuestions(null, true),
        },
      },
      {
        weekStart: "2026-12-07",
        raw: {
          week_start: "2026-12-07",
          respondents: 0,
          suppressed: true,
          questions: makeQuestions(null, true),
        },
      },
      {
        weekStart: "2026-11-30",
        raw: {
          // Server ignored week_start and returned the current week again.
          week_start: "2026-12-28",
          respondents: 4,
          suppressed: false,
          questions: makeQuestions(4.5, false),
        },
      },
      {
        weekStart: "2026-11-23",
        failed: true,
      },
      {
        weekStart: "2026-11-16",
        raw: {
          week_start: "2026-11-16",
          respondents: 2,
          suppressed: false,
          questions: makeQuestions(3.0, false),
        },
      },
    ]);

    expect(weeks.map((w) => [w.weekStart, w.status])).toEqual([
      ["2026-11-16", "invalid"],
      ["2026-11-23", "unavailable"],
      ["2026-11-30", "unavailable"],
      ["2026-12-07", "empty"],
      ["2026-12-14", "suppressed"],
      ["2026-12-21", "suppressed"],
      ["2026-12-28", "ready"],
    ]);

    for (const week of weeks.slice(0, 6)) {
      expect(week.respondents).toBeNull();
      expect(week.means).toEqual({
        satisfaction: null,
        learning: null,
        support: null,
      });
      expect(week.gapReason).toBeTruthy();
    }
    expect(weeks[4].gapReason).toBe(
      "Hidden for privacy (fewer than 3 responses)",
    );
    expect(weeks[5].gapReason).toBe(
      "Hidden for privacy (fewer than 3 responses)",
    );
    expect(JSON.stringify(weeks[5])).not.toMatch(/"respondents":\s*2\b/);

    expect(weeks[6].respondents).toBe(4);
    expect(weeks[6].isSmallSample).toBe(true);
    expect(weeks[6].means).toEqual({
      satisfaction: 4.2,
      learning: null,
      support: 4.0,
    });
  });

  it("keeps baseline wording neutral and converts scores to 0–100 scale", () => {
    expect(surveyMeanToHundred(1)).toBe(0);
    expect(surveyMeanToHundred(3)).toBe(50);
    expect(surveyMeanToHundred(4.25)).toBe(81);
    expect(surveyMeanToHundred(5)).toBe(100);
    expect(scoreToHundred(0.654)).toBe(65);

    const baseline = describeReferenceSource("baseline_6w");
    expect(baseline.kind).toBe("baseline");
    expect(baseline.badgeText.toLowerCase()).not.toContain("target");
    expect(baseline.badgeText.toLowerCase()).not.toContain("goal");
    expect(baseline.shortLabel.toLowerCase()).not.toContain("target");
    expect(baseline.shortLabel.toLowerCase()).not.toContain("goal");

    const agreement = describeReferenceSource("agreement");
    expect(agreement.kind).toBe("agreement");
    expect(agreement.shortLabel).toBe("team agreement");

    const other = describeReferenceSource("internal_ref_code");
    expect(other.shortLabel).not.toContain("internal_ref_code");

    expect(describeCyclePace(14.2, 15.1, "baseline_6w")).toBe(
      "About 6% faster than the 6-week baseline.",
    );
    expect(describeCyclePace(15.0, 15.1, "baseline_6w")).toBe(
      "Close to the 6-week baseline.",
    );
    expect(describeCyclePace(18.0, 15.0, "agreement")).toBe(
      "About 20% slower than the team agreement.",
    );
  });
});
