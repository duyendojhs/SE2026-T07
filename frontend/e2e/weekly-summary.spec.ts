import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN, installApiFixture } from "./fixtures/api";

const cors = {
  "access-control-allow-credentials": "true",
  "access-control-allow-origin": APP_ORIGIN,
};

const facts = [
  {
    fact_id: "F1",
    source: "metric:cycle_time_hours",
    text: "The median pull request cycle time is 11.4 hours, based on 24 merged pull requests.",
  },
  {
    fact_id: "F2",
    source: "metric:review_concentration_hhi",
    text: "Review concentration is 0.35, based on 42 reviews by people.",
  },
  {
    fact_id: "F3",
    source: "finding:review_too_fast",
    text: "Open finding, warning severity: Large pull request approved quickly.",
  },
  {
    fact_id: "F4",
    source: "finding:stale_pr",
    text: "Open finding, warning severity: Stale pull requests.",
  },
];

const OVERFLOW_WIDTHS = [320, 360, 390, 768, 1024, 1366, 1440, 1920];

test.use({ viewport: { width: 390, height: 844 } });

/** Fixture and summary routes shared by the tests below. */
async function openSummary(page: Page) {
  const fixture = await installApiFixture(page);
  const tenant = `${API_ORIGIN}/api/v1/tenants/acme`;
  await page.route(`${tenant}/weekly-summary`, (route) =>
    route.fulfill({
      headers: cors,
      json: {
        status: "template",
        text: facts.map((f) => `${f.text} [${f.fact_id}]`).join(" "),
        provider: "mock",
        citations: facts,
      },
    }),
  );
  return { fixture, tenant };
}

test("a starter question answered late is named, in view and keeps focus", async ({
  page,
}) => {
  const { fixture, tenant } = await openSummary(page);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(`${tenant}/ask`, async (route) => {
    await held;
    await route.fulfill({
      headers: cors,
      json: {
        status: "template",
        text: "Two pull requests are stale [F4].",
        provider: "mock",
        tool: "stale_pr_count",
        as_of: "2026-12-25T00:00:00Z",
        citations: facts.slice(3, 4),
      },
    });
  });
  await page.goto("/weekly-summary");

  const chip = page.getByRole("button", { name: "Stale PRs" });
  // The chip sits at the bottom edge, so an answer would begin below the screen.
  await chip.evaluate((element) => element.scrollIntoView({ block: "end" }));
  await chip.focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("log").filter({ hasText: "Asking: Stale PRs" }),
  ).toBeVisible();
  const field = page.getByLabel("Ask a question about team facts");
  await field.fill("Active findings");
  await chip.focus();
  release();

  const answer = page.getByTestId("qa-answer");
  await expect(answer).toContainText("Question: Stale PRs");
  await expect(answer).toBeInViewport({ ratio: 1 });
  await expect(chip).toBeFocused();
  await expect(field).toHaveValue("Active findings");
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("a long answer leaves the pressed button in view", async ({ page }) => {
  const { fixture, tenant } = await openSummary(page);
  await page.route(`${tenant}/ask`, (route) =>
    route.fulfill({
      headers: cors,
      json: {
        status: "template",
        text: "Two pull requests are stale [F4]. ".repeat(60),
        provider: "mock",
        tool: "stale_pr_count",
        as_of: "2026-12-25T00:00:00Z",
        citations: facts,
      },
    }),
  );
  await page.goto("/weekly-summary");

  const chip = page.getByRole("button", { name: "Stale PRs" });
  await chip.evaluate((element) => element.scrollIntoView({ block: "end" }));
  await chip.focus();
  await page.keyboard.press("Enter");

  const answer = page.getByTestId("qa-answer");
  await expect(answer).toBeVisible();
  expect((await answer.boundingBox())!.height).toBeGreaterThan(844);
  await expect(chip).toBeFocused();
  await expect(chip).toBeInViewport({ ratio: 1 });
  await expect(answer.getByText("Question: Stale PRs")).toBeInViewport({
    ratio: 1,
  });
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("citations open, focus, and dismiss via Escape and second press", async ({
  page,
}) => {
  const { fixture } = await openSummary(page);
  await page.goto("/weekly-summary");

  const f1Link = page.getByRole("link", { name: "Citation [F1]" });
  const f1Row = page.locator("#summary-fact-F1");

  await f1Link.click();
  await expect(f1Row).toHaveAttribute("data-highlighted", "true");
  await expect(f1Row).toBeFocused();

  await page.keyboard.press("Escape");
  await expect(f1Row).not.toHaveAttribute("data-highlighted", "true");
  await expect(f1Link).toBeFocused();

  await f1Link.click();
  await expect(f1Row).toHaveAttribute("data-highlighted", "true");
  await f1Link.click();
  await expect(f1Row).not.toHaveAttribute("data-highlighted", "true");
  await expect(f1Link).toBeFocused();
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("conversation stays in memory only, shows refusal example, and clears on reload", async ({
  page,
}) => {
  const { fixture, tenant } = await openSummary(page);
  await page.route(`${tenant}/ask`, (route) => {
    const body = route.request().postDataJSON() as { question: string };
    if (body.question === "Rank top contributor") {
      return route.fulfill({
        headers: cors,
        json: {
          status: "refusal",
          text: "I can only answer questions about the team's measures and active findings.",
          provider: "none",
          tool: null,
          as_of: "2026-12-25T00:00:00Z",
          citations: [],
        },
      });
    }
    return route.fulfill({
      headers: cors,
      json: {
        status: "template",
        text: "There are 2 stale pull requests [F4].",
        provider: "mock",
        tool: "stale_pr_count",
        as_of: "2026-12-25T00:00:00Z",
        citations: facts.slice(3, 4),
      },
    });
  });

  await page.goto("/weekly-summary");
  const initialUrl = page.url();
  const initialStorage = await page.evaluate(() => ({
    local: localStorage.length,
    session: sessionStorage.length,
  }));

  await page.getByRole("button", { name: "Stale PRs" }).click();
  await expect(page.getByTestId("qa-answer")).toHaveCount(1);

  await page.getByRole("button", { name: /Rank top contributor/ }).click();
  await expect(page.getByTestId("qa-answer")).toHaveCount(2);
  await expect(page.getByTestId("qa-answer").nth(1)).toContainText(
    "No person is scored or ranked.",
  );

  expect(page.url()).toBe(initialUrl);
  const afterStorage = await page.evaluate(() => ({
    local: localStorage.length,
    session: sessionStorage.length,
  }));
  expect(afterStorage).toEqual(initialStorage);

  await page.reload();
  await expect(page.getByTestId("summary-text")).toBeVisible();
  await expect(page.getByTestId("qa-answer")).toHaveCount(0);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("rate limit errors in Q&A show a friendly alert", async ({ page }) => {
  const { fixture, tenant } = await openSummary(page);
  await page.route(`${tenant}/ask`, (route) =>
    route.fulfill({
      status: 429,
      headers: cors,
      json: { detail: "rate_limited" },
    }),
  );

  await page.goto("/weekly-summary");
  await page.getByRole("button", { name: "Stale PRs" }).click();
  const alert = page.getByTestId("qa-error");
  await expect(alert).toContainText(
    "Too many questions right now. Please wait a moment and try again.",
  );
  await expect(alert).not.toContainText("rate_limited");
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("no horizontal overflow across widths and no serious or critical axe violations", async ({
  page,
}) => {
  const { fixture, tenant } = await openSummary(page);
  await page.route(`${tenant}/ask`, (route) => {
    const body = route.request().postDataJSON() as { question: string };
    if (body.question === "Rank top contributor") {
      return route.fulfill({
        headers: cors,
        json: {
          status: "refusal",
          text: "I can only answer questions about the team's measures and active findings.",
          provider: "none",
          tool: null,
          as_of: "2026-12-25T00:00:00Z",
          citations: [],
        },
      });
    }
    return route.fulfill({
      headers: cors,
      json: {
        status: "template",
        text: "There are 2 stale pull requests [F4].",
        provider: "mock",
        tool: "stale_pr_count",
        as_of: "2026-12-25T00:00:00Z",
        citations: facts.slice(3, 4),
      },
    });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/weekly-summary");
  await page.getByRole("link", { name: "Citation [F1]" }).click();
  await page.getByRole("button", { name: "Stale PRs" }).click();
  await page.getByRole("button", { name: /Rank top contributor/ }).click();
  await expect(page.getByTestId("qa-answer")).toHaveCount(2);

  for (const width of OVERFLOW_WIDTHS) {
    await page.setViewportSize({ width, height: 900 });
    // Wait for the shell sidebar padding transition to settle after resize.
    await page.waitForTimeout(260);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, `horizontal overflow at ${width}px`).toBeLessThanOrEqual(
      0,
    );
  }

  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await page.waitForTimeout(260);
    const results = await new AxeBuilder({ page }).analyze();
    const blocking = results.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(
      blocking,
      `axe violations at ${viewport.width}x${viewport.height}: ${JSON.stringify(blocking.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length })))}`,
    ).toEqual([]);
  }
  expect(fixture.unexpectedRequests).toEqual([]);
});

const LONG_ANSWER = "Two pull requests are stale [F4]. ".repeat(8);

async function routeLongAnswers(page: Page, tenant: string) {
  await page.route(`${tenant}/ask`, (route) =>
    route.fulfill({
      headers: cors,
      json: {
        status: "template",
        text: LONG_ANSWER,
        provider: "mock",
        tool: "stale_pr_count",
        as_of: "2026-12-25T00:00:00Z",
        citations: facts,
      },
    }),
  );
}

const QUESTIONS = [
  "Active findings",
  "PRs awaiting review",
  "Median cycle time",
  "Merged PRs last week",
  "Stale PRs",
  "Stale issues",
];

for (const viewport of [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
]) {
  test(`every newest turn is in view and the box scrolls by keyboard at ${viewport.width}px`, async ({
    page,
  }) => {
    const { fixture, tenant } = await openSummary(page);
    await routeLongAnswers(page, tenant);
    await page.setViewportSize(viewport);
    await page.goto("/weekly-summary");

    for (const [index, name] of QUESTIONS.entries()) {
      const chip = page.getByRole("button", { name, exact: true });
      await chip.focus();
      await page.keyboard.press("Enter");
      const turn = page.getByTestId("qa-answer").nth(index);
      await expect(turn.locator("p").first()).toBeInViewport({ ratio: 1 });
      await expect(turn.getByTestId("qa-status")).toBeInViewport({ ratio: 1 });
      await expect(chip).toBeFocused();
      await expect(chip).toBeInViewport({ ratio: 1 });
    }

    const field = page.getByLabel("Ask a question about team facts");
    await field.fill("Open WIP PRs");
    await field.press("Enter");
    const typed = page.getByTestId("qa-answer").nth(QUESTIONS.length);
    await expect(typed.locator("p").first()).toBeInViewport({ ratio: 1 });
    await expect(field).toBeFocused();
    await expect(field).toBeInViewport({ ratio: 1 });

    const box = page.getByRole("region", { name: "Conversation" });
    await box.focus();
    const before = await box.evaluate((element) => element.scrollTop);
    await page.keyboard.press("Home");
    await expect
      .poll(() => box.evaluate((element) => element.scrollTop))
      .toBeLessThan(before);

    const results = await new AxeBuilder({ page }).analyze();
    expect(
      results.violations
        .filter((v) => v.impact === "serious" || v.impact === "critical")
        .map((v) => v.id),
    ).toEqual([]);
    expect(fixture.unexpectedRequests).toEqual([]);
  });
}

for (const viewport of [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
]) {
  test(`clearing by keyboard leaves focus on the question field at ${viewport.width}px`, async ({
    page,
  }) => {
    const { fixture, tenant } = await openSummary(page);
    await routeLongAnswers(page, tenant);
    await page.setViewportSize(viewport);
    await page.goto("/weekly-summary");

    await page.getByRole("button", { name: "Stale PRs" }).click();
    await expect(page.getByTestId("qa-answer")).toHaveCount(1);
    const clear = page.getByRole("button", { name: "Clear conversation" });
    await clear.focus();
    await page.keyboard.press("Enter");

    const field = page.getByLabel("Ask a question about team facts");
    await expect(page.getByText("Conversation cleared.")).toBeVisible();
    await expect(field).toBeFocused();
    await expect(field).toBeInViewport({ ratio: 1 });
    expect(fixture.unexpectedRequests).toEqual([]);
  });
}
