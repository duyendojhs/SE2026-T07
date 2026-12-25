import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN, installApiFixture } from "./fixtures/api";
import { installPagesFixture } from "./fixtures/pages";

test.use({ viewport: { width: 390, height: 844 } });

test("shows what withdrawing ingestion does without sideways scrolling", async ({
  page,
}) => {
  const fixture = await installApiFixture(page);
  await page.goto("/privacy");

  const region = page.getByRole("region", { name: /Consent scopes/ });
  const row = region.getByRole("row").nth(1);
  await expect(row).toContainText("ingestion");
  const effect = row.getByRole("cell").nth(3);
  await expect(effect).toContainText("Effect of withdrawal");
  await effect.scrollIntoViewIfNeeded();

  expect(
    await region.evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(0);
  const box = (await effect.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("keeps the consent table within a tablet-width panel", async ({
  page,
}) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  const fixture = await installApiFixture(page);
  await page.goto("/privacy");

  const region = page.getByRole("region", { name: /Consent scopes/ });
  await expect(region).toBeVisible();
  expect(
    await region.evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(0);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("stacks the consent table while its panel is under 768px", async ({
  page,
}) => {
  // At 860px the panel is wider than the table's 44rem minimum, but with some
  // fonts the content needs more. Checking the layout does not depend on fonts.
  await page.setViewportSize({ width: 860, height: 900 });
  const fixture = await installApiFixture(page);
  await page.goto("/privacy");

  const region = page.getByRole("region", { name: /Consent scopes/ });
  await expect(region.getByRole("table")).toHaveCSS("display", "block");
  expect(
    await region.evaluate((el) => el.scrollWidth - el.clientWidth),
  ).toBeLessThanOrEqual(0);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("explains an invalid audit chain", async ({ page }) => {
  const fixture = await installApiFixture(page);
  const answers: Record<string, unknown> = {
    "/api/v1/tenants/acme/audit/verify": {
      valid: false,
      checked_entries: 0,
      checkpoint_id: "00000000-0000-4000-8000-000000000001",
      reason: "entry hash mismatch",
    },
    "/api/v1/tenants/acme/audit": [
      {
        id: "e1",
        actor_hash: "abcdef0123456789",
        action: "rules.evaluated",
        resource: "tenant:acme",
        created_at: "2026-12-20T08:30:11+00:00",
      },
    ],
  };
  await page.route(`${API_ORIGIN}/api/v1/tenants/acme/audit**`, (route) =>
    route.fulfill({
      headers: {
        "access-control-allow-credentials": "true",
        "access-control-allow-origin": APP_ORIGIN,
      },
      json: answers[new URL(route.request().url()).pathname],
    }),
  );
  await page.goto("/transparency");

  await expect(page.getByTestId("audit-meaning")).toContainText(
    "no longer match its fingerprint",
  );
  await expect(page.getByText("Findings checked")).toBeVisible();
  await expect(page.getByText(/Checked entries/)).toHaveCount(0);
  // The time stays on one line instead of one word per line.
  const time = page.locator("tbody time");
  expect((await time.boundingBox())!.height).toBeLessThan(30);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("puts what the audit check does not cover beside the verdict when wide", async ({
  page,
}) => {
  await installPagesFixture(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/transparency");
  const badge = page.getByTestId("audit-verdict");
  const heading = page.getByRole("heading", {
    name: "What this check does not cover",
  });
  const summary = page.getByText("Technical details");
  const box = async (part: typeof badge) => (await part.boundingBox())!;

  await expect(badge).toBeVisible();
  const beside = await box(heading);
  expect(beside.x).toBeGreaterThan((await box(summary)).x + 200);
  expect(Math.abs(beside.y - (await box(badge)).y)).toBeLessThanOrEqual(4);
  await summary.click();
  expect(await box(heading)).toEqual(beside);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  // Narrow: one column, the limits before the details.
  await page.setViewportSize({ width: 390, height: 844 });
  // Loaded again, so that no resize transition is being measured.
  await page.reload();
  await expect(badge).toBeVisible();
  expect((await box(heading)).y).toBeGreaterThan((await box(badge)).y + 20);
  expect((await box(summary)).y).toBeGreaterThan((await box(heading)).y);
  expect((await box(heading)).x).toBe((await box(summary)).x);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  for (const width of [320, 390, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth -
          document.documentElement.clientWidth,
      ),
      `${width}px`,
    ).toBeLessThanOrEqual(0);
  }
});
