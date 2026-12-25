import { readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import {
  API_ORIGIN,
  APP_ORIGIN,
  ME_READY,
  installApiFixture,
} from "./fixtures/api";

// Read from the source tree so that a new page without a title fails here.
const APP_DIR = join(__dirname, "..", "src", "app");
const ROUTES = readdirSync(APP_DIR, { recursive: true, encoding: "utf8" })
  .map((file) => file.split(/[\\/]/))
  .filter((parts) => parts.at(-1) === "page.tsx")
  .map((parts) => parts.slice(0, -1).filter((part) => !part.startsWith("(")))
  .map((parts) => `/${parts.join("/").replace(/\[[^/]+\]/g, "placeholder")}`);

const SUFFIX = " · GitHub Project Coach";

test("every page has its own title, matching its heading", async ({ page }) => {
  // Only the titles are checked, so the pages get no data.
  await page.route(`${API_ORIGIN}/**`, (route) => route.abort());
  const titles: string[] = [];
  for (const route of [...ROUTES, "/no-such-page"]) {
    await page.goto(route);
    const heading = await page.locator("main h1").first().innerText();
    await expect.soft(page, route).toHaveTitle(heading + SUFFIX);
    titles.push(await page.title());
  }
  expect(new Set(titles).size).toBe(titles.length);
});

test("the title follows the navigation menu", async ({ page }) => {
  await installApiFixture(page);
  await page.goto("/");
  await expect(page).toHaveTitle(`Overview${SUFFIX}`);
  const menu = page.getByRole("navigation", { name: "Main navigation" });
  await menu.getByRole("link", { name: "Consents" }).click();
  await expect(page).toHaveTitle(`Consents${SUFFIX}`);
  await menu.getByRole("link", { name: "Progress" }).click();
  await expect(page).toHaveTitle(`Progress${SUFFIX}`);
});

test("Retry from the keyboard recovers a failed session check", async ({
  page,
}) => {
  const fixture = await installApiFixture(page);
  let retried = false;
  await page.route(`${API_ORIGIN}/api/v1/me`, (route) => {
    return route.fulfill({
      status: retried ? 200 : 500,
      headers: {
        "access-control-allow-credentials": "true",
        "access-control-allow-origin": APP_ORIGIN,
      },
      json: retried ? ME_READY : { detail: "Database unavailable" },
    });
  });
  await page.goto("/settings/consents");
  await expect(
    page.getByRole("alert").filter({ hasText: "Workspace unavailable" }),
  ).toBeVisible();

  await page.getByRole("button", { name: "Retry" }).focus();
  retried = true;
  await page.keyboard.press("Enter");

  await expect(page.getByRole("checkbox")).toHaveCount(4);
  await expect(page.locator("#main-content")).toBeFocused();
  expect(fixture.unexpectedRequests).toEqual([]);
});
