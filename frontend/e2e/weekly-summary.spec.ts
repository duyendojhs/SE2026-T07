import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN, installApiFixture } from "./fixtures/api";

const cors = {
  "access-control-allow-credentials": "true",
  "access-control-allow-origin": APP_ORIGIN,
};

const facts = [1, 2, 3, 4].map((n) => ({
  fact_id: `F${n}`,
  source: `metric:fixture_${n}`,
  text: `Fixture fact number ${n} has a sample size of 11.`,
}));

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
        text: "Two pull requests are stale [F1].",
        provider: "mock",
        citations: facts.slice(0, 1),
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
    page.getByRole("status").filter({ hasText: "Asking: Stale PRs" }),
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
        text: "Two pull requests are stale [F1]. ".repeat(60),
        provider: "mock",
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
