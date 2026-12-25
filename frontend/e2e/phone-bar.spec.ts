import { expect, test } from "@playwright/test";
import { installPagesFixture } from "./fixtures/pages";
import { APP_ORIGIN, ME_READY } from "./fixtures/api";

// GitHub logins have at most 39 characters.
const LONGEST = "a-very-long-login-".padEnd(39, "x");

// 360 and 320 px are phones; 300 px leaves no room for the product name.
for (const [width, named] of [
  [360, true],
  [320, true],
  [300, false],
] as const) {
  test(`the phone bar fits ${width}px with the longest login`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 800 });
    await installPagesFixture(page);
    await page.route("**/api/v1/me", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        headers: {
          "Access-Control-Allow-Origin": APP_ORIGIN,
          "Access-Control-Allow-Credentials": "true",
        },
        body: JSON.stringify({ ...ME_READY, login: LONGEST }),
      }),
    );
    await page.goto("/settings/consents");
    const bar = page.getByRole("banner");
    const account = bar.getByRole("button", { name: /^Signed in as/ });
    await expect(account).toBeVisible();

    for (const button of await bar.getByRole("button").all()) {
      const box = (await button.boundingBox())!;
      expect(box.height).toBeGreaterThanOrEqual(40);
      expect(box.width).toBeGreaterThanOrEqual(40);
      expect(box.x + box.width).toBeLessThanOrEqual(width);
    }
    const name = (await bar.getByText("Project Coach").boundingBox())!;
    // Hidden from sight, it is still read out: a box of one pixel.
    expect(name.width > 1).toBe(named);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      ),
    ).toBeLessThanOrEqual(0);

    await account.click();
    await expect(bar.getByText(LONGEST, { exact: true }).last()).toBeVisible();
    await expect(bar.getByRole("button", { name: "Sign out" })).toBeInViewport({
      ratio: 1,
    });
  });
}
