import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  API_ORIGIN,
  APP_ORIGIN,
  AVATAR_URL,
  installApiFixture,
  ME_READY,
} from "./fixtures/api";

/** Logout and /me as the backend does them; `works` false keeps the session. */
async function mockSession(page: Page, works: boolean) {
  const fixture = await installApiFixture(page);
  const headers = {
    "access-control-allow-credentials": "true",
    "access-control-allow-origin": APP_ORIGIN,
  };
  const logouts: string[] = [];
  await page.route(`${API_ORIGIN}/api/v1/auth/logout`, (route) => {
    logouts.push(route.request().method());
    return works
      ? route.fulfill({
          status: 307,
          headers: { ...headers, location: `${APP_ORIGIN}/` },
        })
      : route.fulfill({ status: 500, headers, json: { detail: "Synthetic" } });
  });
  // The sign-in panels ask whether the demo is on.
  await page.route(`${API_ORIGIN}/api/v1/auth/mode`, (route) =>
    route.fulfill({ headers, json: { demo_mode: false } }),
  );
  // The fixture answers /me until a sign-out has worked.
  await page.route(`${API_ORIGIN}/api/v1/me`, (route) =>
    works && logouts.length > 0
      ? route.fulfill({ status: 401, headers, json: { detail: "Signed out" } })
      : route.fallback(),
  );
  return { fixture, logouts };
}

test.use({ viewport: { width: 390, height: 844 } });

async function signOutByKeyboard(page: Page) {
  await page.goto("/privacy");
  await page.getByRole("button", { name: "Open navigation" }).focus();
  const account = page.getByRole("button", { name: /^Signed in as/ });
  await expect(account).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(account).toBeFocused();
  await page.keyboard.press("Enter");
  const button = page.getByRole("button", { name: "Sign out" });
  await page.keyboard.press("Tab");
  await expect(button).toBeFocused();
  await page.keyboard.press("Enter");
  return button;
}

test("signing out loads /login without the account, also after Back", async ({
  page,
}) => {
  const { fixture, logouts } = await mockSession(page, true);
  await page.goto("/");
  await signOutByKeyboard(page);
  await expect(page).toHaveURL(/\/login$/);
  await expect(
    page.getByRole("heading", { name: "Sign in", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Signed in as")).toHaveCount(0);

  // /privacy was replaced, so Back reaches the page before it.
  // The home address sends a signed-out person back to the sign-in page.
  await page.goBack();
  await expect(page).toHaveURL(/\/login$/);
  await expect(
    page.getByRole("heading", { name: "Sign in", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Signed in as")).toHaveCount(0);
  expect(logouts).toEqual(["POST"]);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("a failed sign-out keeps the page and says so", async ({ page }) => {
  await mockSession(page, false);
  await page.goto("/");
  const button = await signOutByKeyboard(page);
  await expect(
    page.getByRole("alert").filter({ hasText: "sign out" }),
  ).toHaveText("Could not sign out. You may still be signed in.");
  await expect(page).toHaveURL(/\/privacy$/);
  await expect(button).toBeFocused();
  await expect(page.getByText("Signed in as")).toBeAttached();
});

// GitHub logins have at most 39 characters.
const LONGEST = "a-very-long-login-".padEnd(39, "x");

test.describe("desktop sidebar", () => {
  // A short window: the menu scrolls and the bar below it does not.
  test.use({ viewport: { width: 1024, height: 600 } });

  for (const state of ["open", "collapsed"] as const) {
    test(`the account opens upwards, fully on screen, sidebar ${state}`, async ({
      page,
    }) => {
      const { fixture } = await mockSession(page, true);
      await page.route(`${API_ORIGIN}/api/v1/me`, (route) =>
        route.fulfill({
          headers: {
            "access-control-allow-credentials": "true",
            "access-control-allow-origin": APP_ORIGIN,
          },
          json: { ...ME_READY, login: LONGEST },
        }),
      );
      await page.goto("/privacy");
      const sidebar = page.locator("aside");
      const account = sidebar.getByRole("button", { name: /^Signed in as/ });
      await expect(account).toBeVisible();
      if (state === "collapsed") {
        await sidebar.getByRole("button", { name: "Collapse sidebar" }).click();
        await expect(sidebar).toHaveCSS("width", "58px");
      }
      await expect(
        page.getByRole("button", { name: /^Signed in as/ }),
      ).toHaveCount(1);

      // The menu links come first, then the account, then the toggle.
      await sidebar.getByRole("link", { name: "Privacy" }).focus();
      await page.keyboard.press("Tab");
      await expect(account).toBeFocused();
      await expect(account).toBeInViewport({ ratio: 1 });
      await page.keyboard.press("Enter");

      const button = page.getByRole("button", { name: "Sign out" });
      await expect(button).toBeInViewport({ ratio: 1 });
      const full = sidebar.getByText(LONGEST, { exact: true }).last();
      await expect(full).toBeInViewport({ ratio: 1 });
      const trigger = (await account.boundingBox())!;
      const last = (await button.boundingBox())!;
      expect(last.y + last.height).toBeLessThanOrEqual(trigger.y);
      // Nothing clips or covers it: a press there reaches the button.
      await button.click({ trial: true });

      const results = await new AxeBuilder({ page }).analyze();
      expect(
        results.violations
          .filter((v) => v.impact === "serious" || v.impact === "critical")
          .map((v) => v.id),
      ).toEqual([]);

      await page.keyboard.press("Escape");
      await expect(button).toBeHidden();
      await expect(account).toBeFocused();
      await page.keyboard.press("Tab");
      await expect(
        sidebar.getByRole("button", { name: /sidebar$/ }),
      ).toBeFocused();
      expect(fixture.unexpectedRequests).toEqual([]);
    });
  }
});

test.describe("avatar", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  /** Opens a page and counts the requests to the avatar host. */
  async function open(page: Page, me: object = {}) {
    const { fixture } = await mockSession(page, true);
    await page.route("**/api/v1/me", (route) =>
      route.fulfill({
        headers: {
          "access-control-allow-credentials": "true",
          "access-control-allow-origin": APP_ORIGIN,
        },
        json: { ...ME_READY, ...me },
      }),
    );
    const asked: string[] = [];
    page.on("request", (request) => {
      if (new URL(request.url()).hostname === new URL(AVATAR_URL).hostname)
        asked.push(request.url());
    });
    const account = page
      .locator("aside")
      .getByRole("button", { name: /^Signed in as/ });
    return { fixture, asked, account };
  }

  test("shows the picture in the sidebar, open and collapsed", async ({
    page,
  }) => {
    const { fixture, asked, account } = await open(page);
    await page.goto("/privacy");
    const picture = account.locator("img");
    await expect(picture).toHaveCSS("opacity", "1");
    await page.getByRole("button", { name: "Collapse sidebar" }).click();
    await expect(picture).toBeVisible();
    expect(asked).toEqual([AVATAR_URL]);
    expect(fixture.unexpectedRequests).toEqual([]);
  });

  test("shows the first letter when GitHub is blocked", async ({ page }) => {
    const { account } = await open(page);
    await page.route(AVATAR_URL, (route) => route.abort());
    await page.goto("/privacy");
    await expect(account.getByText("B", { exact: true })).toBeVisible();
    await expect(account.locator("img")).toHaveCount(0);
  });

  test("asks for no picture in demo mode", async ({ page }) => {
    const { asked, account } = await open(page, { demo_mode: true });
    await page.goto("/privacy");
    await expect(account.getByText("B", { exact: true })).toBeVisible();
    await page.waitForLoadState("networkidle");
    expect(asked).toEqual([]);
  });
});
