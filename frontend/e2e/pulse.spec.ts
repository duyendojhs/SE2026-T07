import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN } from "./fixtures/api";
import { installPagesFixture } from "./fixtures/pages";

const CORS = {
  "access-control-allow-credentials": "true",
  "access-control-allow-origin": APP_ORIGIN,
};

function makeWeek(
  weekStart: string,
  respondents: number | null,
  suppressed: boolean,
  means: { satisfaction: number; learning: number; support: number } | null,
) {
  return {
    week_start: weekStart,
    respondents,
    suppressed,
    questions: {
      satisfaction: {
        mean: suppressed || !means ? null : means.satisfaction,
        suppressed,
      },
      learning: {
        mean: suppressed || !means ? null : means.learning,
        suppressed,
      },
      support: {
        mean: suppressed || !means ? null : means.support,
        suppressed,
      },
    },
  };
}

const MULTI_WEEK_HISTORY: Record<string, unknown> = {
  "2026-12-28": makeWeek("2026-12-28", 4, false, {
    satisfaction: 4.0,
    learning: 3.75,
    support: 4.25,
  }),
  "2026-12-21": makeWeek("2026-12-21", 2, true, null),
  "2026-12-14": makeWeek("2026-12-14", 5, false, {
    satisfaction: 3.6,
    learning: 3.9,
    support: 3.8,
  }),
  "2026-12-07": makeWeek("2026-12-07", null, true, null),
  "2026-11-30": makeWeek("2026-11-30", 0, true, null),
  "2026-11-23": makeWeek("2026-11-23", 6, false, {
    satisfaction: 3.5,
    learning: 3.4,
    support: 3.7,
  }),
};

async function installMultiWeekFixture(
  page: Page,
  targetSource: "agreement" | "baseline_6w" = "agreement",
) {
  const fixture = await installPagesFixture(page);
  await page.route(
    `${API_ORIGIN}/api/v1/tenants/acme/pulse/aggregate*`,
    (route) => {
      const url = new URL(route.request().url());
      const week = url.searchParams.get("week_start") ?? "2026-12-28";
      const body = MULTI_WEEK_HISTORY[week];
      if (!body) {
        return route.fulfill({ status: 404, headers: CORS, json: {} });
      }
      return route.fulfill({ headers: CORS, json: body });
    },
  );
  await page.route(
    `${API_ORIGIN}/api/v1/tenants/acme/pulse/perception-gap`,
    (route) =>
      route.fulfill({
        headers: CORS,
        json: {
          window_start: "2026-12-07T12:00:00+00:00",
          window_end: "2026-12-28T12:00:00+00:00",
          min_n: 5,
          merged_prs: 14,
          reviews_counted: 22,
          target_source: targetSource,
          status: "measured",
          flow_score: 0.2,
          collab_score: 0.65,
          composite: 0.43,
          median_cycle_hours: 14.2,
          target_cycle_hours: 15.1,
        },
      }),
  );
  return fixture;
}

async function expectNoSeriousAxe(page: Page, label: string) {
  const results = await new AxeBuilder({ page }).analyze();
  const blocking = results.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(
    blocking,
    `${label}: ${blocking.map((v) => `${v.id} (${v.impact})`).join(", ")}`,
  ).toEqual([]);
}

test("multi-week trend hides suppressed counts everywhere and keeps keyboard navigation working", async ({
  page,
}) => {
  const fixture = await installMultiWeekFixture(page, "baseline_6w");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/pulse");

  const trend = page.getByRole("figure", { name: "Weekly pulse trend" });
  await expect(trend).toBeVisible();
  await expect(trend.getByTestId("trend-gap")).toHaveCount(3);
  await expect(trend.getByTestId("pulse-trend-line-satisfaction")).toHaveCount(
    0,
  );

  // Suppressed weeks must not expose exact counts (1 or 2) in text, table, or labels.
  const trendText = await trend.textContent();
  expect(trendText).toContain("Hidden for privacy (fewer than 3 responses)");
  expect(trendText).toContain("No responses yet");
  expect(trendText).not.toMatch(/\b[12] respondents?\b/i);

  const marks = trend.getByRole("group", {
    name: "Weekly pulse trend, by week",
  });
  const buttons = marks.getByRole("button");
  await expect(buttons).toHaveCount(6);
  const suppressedMark = buttons.nth(4);
  await expect(suppressedMark).toHaveAttribute(
    "aria-label",
    /Hidden for privacy \(fewer than 3 responses\)/,
  );
  await expect(suppressedMark).not.toHaveAttribute(
    "aria-label",
    /\b[12] respondents?\b/i,
  );

  await buttons.first().focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("chart-tooltip")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("chart-tooltip")).toHaveCount(0);

  // Neutral baseline wording without calling it a target or goal.
  const comparison = page
    .getByRole("heading", {
      name: "Does how the team feels match what the data shows?",
    })
    .locator("xpath=ancestor::section[1]");
  await expect(comparison).toContainText("6-week baseline");
  await expect(comparison).toContainText(/neutral reference, not a goal/i);
  await expect(comparison).not.toContainText(/\btarget\b/i);
  await expect(comparison).not.toContainText(
    /Flow score|Collaboration score|Composite|baseline_6w/i,
  );

  await expectNoSeriousAxe(page, "pulse desktop multi-week baseline");
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("pulse has no horizontal overflow from 360 to 1920 px and keeps 40 px phone touch targets", async ({
  page,
}) => {
  const fixture = await installMultiWeekFixture(page, "agreement");
  for (const width of [360, 390, 768, 1024, 1366, 1440, 1920]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/pulse");
    await expect(
      page.getByRole("figure", { name: "Weekly pulse trend" }),
    ).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, `horizontal overflow at ${width}px`).toBeLessThanOrEqual(
      0,
    );
  }

  // Phone touch targets and axe check at 390x844.
  await page.setViewportSize({ width: 390, height: 844 });
  const labelBox = await page
    .getByRole("radio", { name: /^Overall satisfaction: 4 — High$/ })
    .locator("xpath=ancestor::label[1]")
    .boundingBox();
  expect(labelBox?.width ?? 0).toBeGreaterThanOrEqual(40);
  expect(labelBox?.height ?? 0).toBeGreaterThanOrEqual(40);

  await expectNoSeriousAxe(page, "pulse mobile multi-week");
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("submitted state uses accurate pseudonymous wording and respects reduced motion", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const fixture = await installMultiWeekFixture(page, "agreement");
  await page.route(
    `${API_ORIGIN}/api/v1/tenants/acme/pulse/responses`,
    (route) =>
      route.fulfill({
        status: 201,
        headers: CORS,
        json: { id: "r1", week_start: "2026-12-28", submitted: true },
      }),
  );
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/pulse");

  const radio = page.getByRole("radio", {
    name: /^Overall satisfaction: 4 — High$/,
  });
  await radio.focus();
  await expect(radio).toBeFocused();
  await page.keyboard.press(" ");
  await expect(radio).toBeChecked();

  await page
    .getByRole("radio", { name: /^Learning & growth: 4 — High$/ })
    .check();
  await page
    .getByRole("radio", { name: /^Support & collaboration: 5 — Very high$/ })
    .check();
  await page.getByRole("button", { name: "Submit weekly pulse" }).click();

  const status = page
    .getByRole("main")
    .getByRole("status")
    .filter({ hasText: "has been recorded" });
  await expect(status).toBeVisible();
  await expect(status).not.toContainText(/never linked back to your login/i);
  await expectNoSeriousAxe(page, "pulse submitted reduced-motion");
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("the consent link of the survey is at least 24 px high", async ({
  page,
}) => {
  await installMultiWeekFixture(page);
  await page.route(`${API_ORIGIN}/api/v1/tenants/acme/me/consents`, (route) =>
    route.fulfill({ headers: CORS, json: { version: 1, scopes: [] } }),
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/pulse");
  const box = await page
    .getByRole("link", { name: "Open consent settings" })
    .boundingBox();
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(24);
});
