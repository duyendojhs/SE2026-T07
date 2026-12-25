import { expect, test } from "@playwright/test";
import { FINDING, installPagesFixture } from "./fixtures/pages";

test("the findings filters and Clear filters share one height", async ({
  page,
}) => {
  await installPagesFixture(page);
  await page.goto("/findings");
  const controls = [
    page.getByRole("combobox", { name: "Kind" }),
    page.getByRole("combobox", { name: "Status" }),
    page.getByRole("button", { name: "Clear filters" }),
  ];
  const heights: number[] = [];
  for (const control of controls) {
    heights.push((await control.boundingBox())!.height);
  }
  expect(Math.max(...heights) - Math.min(...heights)).toBeLessThanOrEqual(1);
});

test("measured values sit next to their names", async ({ page }) => {
  await installPagesFixture(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/findings/placeholder");
  await expect(
    page.getByRole("heading", { name: FINDING.title, exact: true }),
  ).toBeVisible();
  const name = await page.locator("dl dt").first().boundingBox();
  const value = await page.locator("dl dd").first().boundingBox();
  expect(value!.x - name!.x).toBeLessThan(420);
});
