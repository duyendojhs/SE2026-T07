import { expect, test } from "@playwright/test";
import { API_ORIGIN, ME_READY, installApiFixture } from "./fixtures/api";

test("loads the production dashboard with fixture data and assets", async ({
  page,
}) => {
  const fixture = await installApiFixture(page);
  const failedAssets: string[] = [];
  const loadedAssets = new Set<string>();
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("response", (response) => {
    const type = response.request().resourceType();
    if (type !== "stylesheet" && type !== "script") return;
    loadedAssets.add(type);
    if (response.status() >= 400) {
      failedAssets.push(`${type} ${response.status()} ${response.url()}`);
    }
  });

  await page.goto("/");
  await expect(
    page.getByRole("heading", { level: 1, name: "Overview" }),
  ).toBeVisible();
  await expect(page.getByTestId("kpi-prs_awaiting_review")).toHaveText("3");
  await expect(page.getByText("No open findings right now.")).toBeVisible();
  await expect(
    page.locator("#repositories").getByText("fixture/example"),
  ).toBeVisible();
  // The footer has links with some of the same names as the menu.
  const menu = page.getByRole("navigation", { name: "Main navigation" });
  await expect(menu.getByRole("link", { name: "Progress" })).toBeVisible();
  await expect(menu.getByRole("link", { name: "Consents" })).toBeVisible();

  expect(loadedAssets).toEqual(new Set(["stylesheet", "script"]));
  expect(failedAssets).toEqual([]);
  await expect(page.locator('meta[name="gpc-api-origin"]')).toHaveAttribute(
    "content",
    API_ORIGIN,
  );
  expect(pageErrors).toEqual([]);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("switches Replay weeks and updates the selected metrics", async ({
  page,
}) => {
  const fixture = await installApiFixture(page);
  await page.goto("/progress");
  await expect(
    page.getByRole("heading", { name: /Last 4 weeks/ }),
  ).toBeVisible();

  await page.getByRole("button", { name: "Repo Replay" }).click();
  const weeks = page.getByRole("radio");
  await expect(weeks).toHaveCount(8);
  await expect(
    page.getByRole("heading", { name: /Selected week/ }),
  ).toContainText("Dec 24, 2026");
  const selectedWeek = page
    .getByRole("heading", { name: /Selected week/ })
    .locator("..");
  await expect(selectedWeek.locator("dl dd").nth(0)).toHaveText("3");

  await weeks.nth(0).click();
  await expect(
    page.getByRole("heading", { name: /Selected week/ }),
  ).toContainText("Nov 5, 2026");
  await expect(selectedWeek.locator("dl dd").nth(0)).toHaveText("1");
  await expect(selectedWeek.locator("dl dd").nth(2)).toHaveText("3");
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("opens consent settings without mutating read-only state", async ({
  page,
}) => {
  const fixture = await installApiFixture(page, {
    me: ME_READY,
  });
  await page.goto("/settings/consents");
  await expect(
    page.getByRole("heading", { level: 1, name: "Consents" }),
  ).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(4);
  await expect(
    page.getByRole("checkbox", { name: /Contribution map/ }),
  ).toBeChecked();
  await expect(
    page.getByRole("checkbox", { name: /Repository activity/ }),
  ).not.toBeChecked();
  await expect(page.getByRole("button", { name: /Withdraw/ })).toHaveCount(1);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("shows a backend error state and keeps retry available", async ({
  page,
}) => {
  const fixture = await installApiFixture(page, {
    dashboard: {
      status: 503,
      body: { detail: "Synthetic dashboard failure" },
    },
  });
  await page.goto("/");
  await expect(
    page.getByText("The server had a problem. Try again in a moment.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("shows a failed sync as an alert without moving the page", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const fixture = await installApiFixture(page, {
    sync: {
      body: {
        status: "error",
        counts: { issues: 0 },
        errors: ["issues: GitHubAPIError"],
        backfill_days: 90,
      },
    },
  });
  await page.goto("/");
  const button = page.getByRole("button", { name: "Sync now", exact: true });
  await button.scrollIntoViewIfNeeded();
  await button.focus();
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(0);

  const reloaded = page.waitForResponse(/\/dashboard$/);
  await page.keyboard.press("Enter");
  await reloaded;

  const alert = page.locator("main").getByRole("alert");
  await expect(alert).toContainText("Sync failed.");
  await expect(alert).toBeInViewport({ ratio: 1 });
  await expect(button).toBeFocused();
  // The message may scroll into view; it must not send the reader to the top.
  const after = await page.evaluate(() => window.scrollY);
  expect(after).toBeGreaterThanOrEqual(before);
  expect(after - before).toBeLessThan(200);
  expect(fixture.unexpectedRequests).toEqual([]);
});
