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

test("small links and disclosures are about 40 px high on a phone", async ({
  page,
}) => {
  await installPagesFixture(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/findings/placeholder");
  await expect(
    page.getByRole("heading", { name: FINDING.title, exact: true }),
  ).toBeVisible();
  const links = [
    page.getByRole("link", { name: "← Findings" }),
    page.getByRole("link", { name: "Back to findings" }),
  ];
  for (const link of links) {
    expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(40);
  }
  for (const link of await page.getByRole("link", { name: /new tab/ }).all()) {
    expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(40);
  }

  await page.goto("/transparency");
  const summary = page.locator("summary").filter({ hasText: "Technical" });
  expect((await summary.boundingBox())!.height).toBeGreaterThanOrEqual(40);
  const actor = page.locator("tbody summary").first();
  expect((await actor.boundingBox())!.height).toBeGreaterThanOrEqual(40);
  await actor.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("a".repeat(64)).first()).toBeVisible();
});
