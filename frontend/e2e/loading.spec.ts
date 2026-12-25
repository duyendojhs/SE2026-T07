import { expect, test } from "@playwright/test";
import { API_ORIGIN } from "./fixtures/api";
import { installPagesFixture } from "./fixtures/pages";

const PAGES = [
  "/",
  "/progress",
  "/findings",
  "/findings/placeholder",
  "/contribution-map",
  "/collaboration-graph",
  "/settings/consents",
  "/transparency",
];

for (const path of PAGES) {
  test(`${path} does not jump when its data arrives`, async ({ page }) => {
    await installPagesFixture(page);
    // Every answer but the session takes a while.
    await page.route(`${API_ORIGIN}/api/v1/tenants/**`, async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      await route.fallback();
    });
    await page.addInitScript(() => {
      const seen = window as unknown as { shift: number };
      seen.shift = 0;
      new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) {
          seen.shift += (entry as PerformanceEntry & { value: number }).value;
        }
      }).observe({ type: "layout-shift", buffered: true });
    });
    for (const size of [
      { width: 1440, height: 900 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(size);
      await page.goto(path);
      await expect(page.locator("[data-placeholder]").first()).toBeAttached();
      // Count from the page's own loading state: the step before it, the
      // workspace check, belongs to the shell.
      await page.waitForTimeout(200);
      await page.evaluate(
        () => ((window as unknown as { shift: number }).shift = 0),
      );
      await expect(page.locator("[data-placeholder]")).toHaveCount(0);
      await page.waitForTimeout(300);
      const shift = await page.evaluate(
        () => (window as unknown as { shift: number }).shift,
      );
      console.log(`SHIFT ${path} ${size.width} ${shift.toFixed(3)}`);
      expect(shift, `${size.width}px`).toBeLessThan(0.1);
    }
  });
}

test("loading is told apart from an empty page, with or without motion", async ({
  page,
}) => {
  await installPagesFixture(page);
  // Never answered: the page stays in its loading state.
  await page.route(`${API_ORIGIN}/api/v1/tenants/**`, () => {});
  const shapes = page.locator("[data-placeholder]").first();
  const look = () =>
    shapes.evaluate((node) => ({
      animation: getComputedStyle(node).animationName,
      words: getComputedStyle(node, "::before").content,
      height: node.getBoundingClientRect().height,
    }));

  await page.goto("/progress");
  const moving = await look();
  expect(moving.animation).toBe("pulse");
  expect(moving.words).toBe("none");

  await page.emulateMedia({ reducedMotion: "reduce" });
  const still = await look();
  expect(still.animation).toBe("none");
  expect(still.words).toContain("Loading progress");
  expect(still.height).toBe(moving.height);
});
