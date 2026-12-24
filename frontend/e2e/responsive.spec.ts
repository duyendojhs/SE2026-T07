import { expect, test } from "@playwright/test";
import { installApiFixture } from "./fixtures/api";
import { loadRoute, ROUTES } from "./fixtures/routes";

const VIEWPORTS = [
  { name: "mobile", width: 390, height: 844 },
  { name: "desktop", width: 1366, height: 768 },
] as const;

for (const route of ROUTES) {
  for (const viewport of VIEWPORTS) {
    test(`${route.name} is usable at ${viewport.width}x${viewport.height}`, async ({
      page,
    }) => {
      await page.setViewportSize({
        width: viewport.width,
        height: viewport.height,
      });
      const fixture = await installApiFixture(page);
      await loadRoute(page, route);

      const dimensions = await page.evaluate(() => {
        const main = document.querySelector("main");
        if (!main) throw new Error("Main content landmark is missing.");
        const rect = main.getBoundingClientRect();
        return {
          viewportWidth: window.innerWidth,
          documentWidth: document.documentElement.scrollWidth,
          bodyWidth: document.body.scrollWidth,
          mainLeft: rect.left,
          mainRight: rect.right,
        };
      });
      expect(dimensions.documentWidth).toBeLessThanOrEqual(
        dimensions.viewportWidth,
      );
      expect(dimensions.bodyWidth).toBeLessThanOrEqual(
        dimensions.viewportWidth,
      );
      expect(dimensions.mainLeft).toBeGreaterThanOrEqual(0);
      expect(dimensions.mainRight).toBeLessThanOrEqual(
        dimensions.viewportWidth,
      );

      if (route.path === "/progress" && viewport.name === "mobile") {
        const tableRegion = page.getByTestId("weekly-table-scroll");
        const scroll = await tableRegion.evaluate((element) => ({
          clientWidth: element.clientWidth,
          scrollWidth: element.scrollWidth,
          overflowX: getComputedStyle(element).overflowX,
        }));
        expect(scroll.overflowX).toBe("auto");
        expect(scroll.scrollWidth).toBeGreaterThanOrEqual(scroll.clientWidth);
      }

      await page.keyboard.press("Tab");
      const skipLink = page.getByRole("link", { name: "Skip to content" });
      await expect(skipLink).toBeFocused();
      expect(
        await skipLink.evaluate(
          (element) => getComputedStyle(element).outlineStyle,
        ),
      ).not.toBe("none");
      await page.keyboard.press("Enter");
      await expect(page.locator("#main-content")).toBeFocused();

      if (viewport.name === "mobile") {
        const menuButton = page.getByRole("button", {
          name: "Open navigation",
        });
        await expect(menuButton).toBeVisible();
        await expect(menuButton).toBeEnabled();
        await menuButton.focus();
        await page.keyboard.press("Enter");

        const navigation = page.getByRole("dialog", {
          name: "Navigation menu",
        });
        await expect(navigation).toBeVisible();
        const consentsLink = navigation.getByRole("link", { name: "Consents" });
        await expect(consentsLink).toBeVisible();
        await consentsLink.focus();
        await page.keyboard.press("Enter");
      } else {
        const consentsLink = page.getByRole("link", {
          name: "Consents",
          exact: true,
        });
        await expect(consentsLink).toBeVisible();
        await expect(consentsLink).toBeEnabled();
        await consentsLink.focus();
        await page.keyboard.press("Enter");
      }
      await expect(page).toHaveURL(/\/settings\/consents$/);
      expect(fixture.unexpectedRequests).toEqual([]);
    });
  }
}
