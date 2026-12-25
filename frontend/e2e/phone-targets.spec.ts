import { expect, test, type Locator } from "@playwright/test";
import { installPagesFixture } from "./fixtures/pages";

/** About 40 px: what a thumb needs. */
const PHONE_TARGET = 40;

async function tall(...targets: Locator[]): Promise<void> {
  for (const target of targets) {
    await expect(target).toBeVisible();
    expect
      .soft((await target.boundingBox())!.height, String(target))
      .toBeGreaterThanOrEqual(PHONE_TARGET);
  }
}

test.use({ viewport: { width: 390, height: 844 } });

test("small controls are tall enough on a phone", async ({ page }) => {
  const fixture = await installPagesFixture(page);

  await page.goto("/progress");
  await tall(
    page
      .getByRole("group", { name: "Time window" })
      .getByRole("button")
      .first(),
  );

  await page.goto("/weekly-summary");
  await tall(
    page.getByRole("button", { name: "Stale PRs" }),
    page.getByRole("button", { name: /Rank top contributor/ }),
  );

  await page.getByRole("button", { name: "Privacy & Cookies" }).click();
  const dialog = page.getByRole("dialog");
  await tall(
    dialog.locator("label", { hasText: "Allow" }),
    dialog.getByRole("link", { name: /Manage permissions/ }),
  );
  expect(fixture.unexpectedRequests).toEqual([]);
});
