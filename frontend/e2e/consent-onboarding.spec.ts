import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN, CONSENTS } from "./fixtures/api";
import { installPagesFixture } from "./fixtures/pages";

const headers = {
  "access-control-allow-credentials": "true",
  "access-control-allow-origin": APP_ORIGIN,
  "access-control-allow-headers": "content-type, x-csrf-token",
};

/** A person who never chose; grants are answered here, never by a server. */
async function open(page: Page) {
  const fixture = await installPagesFixture(page);
  const posted: string[] = [];
  await page.route(`${API_ORIGIN}/api/v1/tenants/acme/me/consents`, (route) => {
    const request = route.request();
    if (request.method() === "POST") {
      posted.push((request.postDataJSON() as { scope: string }).scope);
      return route.fulfill({ headers, json: {} });
    }
    if (request.method() === "OPTIONS") return route.fulfill({ headers });
    return route.fulfill({
      headers,
      json: {
        ...CONSENTS,
        scopes: CONSENTS.scopes.map((scope) => ({
          ...scope,
          granted: posted.includes(scope.scope),
          granted_at: null,
          withdrawn_at: null,
        })),
      },
    });
  });
  await page.goto("/");
  const panel = page.getByRole("region", { name: "Choose what you share" });
  await expect(panel).toBeVisible();
  return { fixture, posted, panel };
}

for (const viewport of [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
  { width: 360, height: 800 },
]) {
  test(`the first choice fits ${viewport.width}px and passes axe`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    const { fixture, panel } = await open(page);
    // The page below is there and works without an answer.
    await expect(
      page.getByRole("heading", { name: "Overview", level: 1 }),
    ).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      ),
    ).toBeLessThanOrEqual(0);
    for (const button of await panel.getByRole("button").all()) {
      expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(36);
    }
    const results = await new AxeBuilder({ page }).analyze();
    expect(
      results.violations
        .filter((v) => v.impact === "serious" || v.impact === "critical")
        .map((v) => v.id),
    ).toEqual([]);
    expect(fixture.unexpectedRequests).toEqual([]);
  });
}

test("saving by keyboard grants the ticked scopes and keeps focus", async ({
  page,
}) => {
  const { fixture, posted, panel } = await open(page);
  await panel.getByRole("checkbox", { name: "Weekly pulse" }).focus();
  await page.keyboard.press("Space");
  await panel.getByRole("button", { name: "Save choices" }).focus();
  await page.keyboard.press("Enter");

  const done = page.getByText("Your choices are saved: Weekly pulse.");
  await expect(done).toBeInViewport();
  await expect(done.locator("..")).toBeFocused();
  await expect(panel).toHaveCount(0);
  expect(posted).toEqual(["pulse"]);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("Continue lasts until a reload, and nothing is stored", async ({
  page,
}) => {
  const { posted, panel } = await open(page);
  const stored = () =>
    page.evaluate(() => [
      localStorage.length,
      sessionStorage.length,
      document.cookie,
    ]);
  const before = await stored();
  await panel
    .getByRole("button", { name: "Continue without granting" })
    .click();
  await expect(panel).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Overview", level: 1 }),
  ).toBeFocused();
  expect(await stored()).toEqual(before);
  expect(posted).toEqual([]);

  await page.reload();
  await expect(panel).toBeVisible();
});
