import { describe, expect, it } from "vitest";
import {
  auditActionName,
  auditResourceName,
  customMetricName,
  findingSample,
  metricName,
  ruleClearsWhen,
  ruleName,
  sourceName,
} from "@/shared/lib/labels";

describe("plain names", () => {
  it("gives an unknown identifier a neutral name", () => {
    expect(ruleName("brand_new_rule")).toBe("Other finding type");
    expect(ruleName("toString")).toBe("Other finding type");
    expect(metricName("brand_new_metric")).toBe("Other measure");
    expect(auditActionName("brand.new")).toBe("Other action");
    expect(auditResourceName("brand.new", "brand_new:1")).toBe(
      "Other resource",
    );
    expect(sourceName("brand_new")).toBe("Team data");
    expect(ruleClearsWhen("brand_new_rule", {})).toBe("Not available.");
  });

  it.each(["acme", ""])(
    "does not cut a resource without its delimiter (%j)",
    (resource) => {
      expect(auditResourceName("github.backfill", resource)).toBe(
        "Repository data",
      );
      expect(auditResourceName("brand.new", resource)).toBe("Other resource");
    },
  );

  it("does not take a longer word for a kind it knows", () => {
    expect(auditResourceName("brand.new", "members")).toBe("Other resource");
  });

  it("keeps a metric the team named itself readable", () => {
    expect(customMetricName("docs_age_days")).toBe(
      "Custom metric “docs age days”",
    );
    expect(customMetricName("wip_count")).toBe(
      "Open pull requests, without drafts",
    );
  });

  // Thresholds: backend/app/rules/definitions and metrics/service.py.
  it.each([
    ["review_concentration", "below 0.5, or there are fewer than 6 reviews"],
    ["review_latency", "48 hours or less, or fewer than 6 pull requests"],
    ["review_too_fast", "fewer than 400 changed lines"],
    ["stale_issue", "for 14 days or more"],
    ["stale_pr", "for 14 days or more"],
    ["wip_limit", "5 or fewer pull requests are open"],
  ])("states the shipped limit of %s", (rule, words) => {
    expect(ruleClearsWhen(rule, {})).toContain(words);
  });

  it.each([
    ["review_concentration", 0.4, "below 0.4,"],
    ["review_latency", 24, "24 hours or less"],
    ["wip_limit", 3, "3 or fewer"],
  ])(
    "states the limit a working agreement set for %s",
    (rule, limit, words) => {
      expect(ruleClearsWhen(rule, { threshold_value: limit })).toContain(words);
    },
  );

  it("does not take the line count of review_too_fast from the evidence", () => {
    expect(ruleClearsWhen("review_too_fast", { threshold_value: 1 })).toContain(
      "fewer than 400 changed lines",
    );
  });

  it("says what a sample size counts", () => {
    expect(findingSample("stale_issue", 1)).toBe("Based on 1 issue on record");
    expect(findingSample("review_latency", 7)).toBe(
      "Based on 7 reviewed pull requests",
    );
    expect(findingSample("wip_limit", 0)).toBe("Sample size: 0");
  });
});
