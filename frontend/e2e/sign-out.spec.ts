import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN, installApiFixture } from "./fixtures/api";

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
  await page.goBack();
  await expect(
    page.getByRole("heading", { name: "Sign in required" }),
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
