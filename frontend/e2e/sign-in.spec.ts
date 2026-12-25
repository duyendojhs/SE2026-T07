import { expect, test } from "@playwright/test";
import { installPagesFixture } from "./fixtures/pages";

for (const width of [390, 360]) {
  test(`sign-in stands alone and starts with signing in at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 740 });
    await installPagesFixture(page);
    await page.goto("/login");

    const github = page.getByRole("link", { name: "Sign in with GitHub" });
    await expect(github).toBeInViewport();
    await expect(page.getByRole("navigation")).toHaveCount(0);
    await expect(page.getByRole("contentinfo")).toHaveCount(0);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - innerWidth,
      ),
    ).toBeLessThanOrEqual(0);

    await page.keyboard.press("Tab");
    await expect(
      page.getByRole("link", { name: "Skip to content" }),
    ).toBeFocused();

    const opener = page.getByRole("button", { name: "Cookie details" });
    await opener.focus();
    await page.keyboard.press("Enter");
    await expect(
      page.getByRole("dialog", { name: "Privacy & Cookie Settings" }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(opener).toBeFocused();
  });
}
