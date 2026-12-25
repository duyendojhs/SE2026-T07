import { expect, test } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN, installApiFixture } from "./fixtures/api";

test.use({ viewport: { width: 390, height: 844 } });

test("the week column stays visible when the table is scrolled", async ({
  page,
}) => {
  const fixture = await installApiFixture(page);
  await page.goto("/progress");
  const wrapper = page.getByTestId("weekly-table-scroll");
  const week = wrapper.getByRole("cell").first();
  await expect(week).toBeVisible();

  const scrolled = await wrapper.evaluate((element) => {
    element.scrollLeft = element.scrollWidth;
    return element.scrollLeft;
  });
  expect(scrolled).toBeGreaterThan(0);

  const region = (await wrapper.boundingBox())!;
  const cell = (await week.boundingBox())!;
  expect(Math.abs(cell.x - region.x)).toBeLessThan(2);
  await expect(week).toBeInViewport();
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("a failed first load is an alert and Retry keeps focus", async ({
  page,
}) => {
  const fixture = await installApiFixture(page);
  let calls = 0;
  await page.route(`${API_ORIGIN}/api/v1/tenants/acme/progress?*`, (route) =>
    ++calls > 2
      ? route.fallback()
      : route.fulfill({
          status: 500,
          headers: {
            "access-control-allow-credentials": "true",
            "access-control-allow-origin": APP_ORIGIN,
          },
          json: { detail: "Progress is unavailable" },
        }),
  );
  await page.goto("/progress");
  // Next.js keeps its own alert element on the page.
  const alert = page.getByRole("main").getByRole("alert");
  await expect(alert).toHaveText(
    "The server had a problem. Try again in a moment.",
  );

  const retry = page.getByRole("button", { name: "Retry" });
  await retry.focus();
  await page.keyboard.press("Enter");
  await expect(retry).toBeFocused();

  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("heading", { name: /^Last 4 weeks/ }),
  ).toBeFocused();
  expect(fixture.unexpectedRequests).toEqual([]);
});
