import { expect, test } from "@playwright/test";
import {
  API_ORIGIN,
  APP_ORIGIN,
  CONSENTS,
  installApiFixture,
} from "./fixtures/api";

const granting = (...scopes: string[]) => ({
  body: {
    ...CONSENTS,
    scopes: CONSENTS.scopes.map((state) => ({
      ...state,
      granted: scopes.includes(state.scope),
    })),
  },
});

test.use({ viewport: { width: 390, height: 844 } });

test("one press on Repository activity asks first and sends nothing", async ({
  page,
}) => {
  // The fixture records every POST as unexpected.
  const fixture = await installApiFixture(page, {
    consents: granting("ingestion"),
  });
  await page.goto("/settings/consents");

  await page.getByRole("checkbox", { name: /Repository activity/ }).click();

  await expect(
    page.getByRole("group", { name: "Withdraw repository activity consent?" }),
  ).toBeInViewport();
  await expect(
    page.getByRole("checkbox", { name: /Repository activity/ }),
  ).toBeChecked();
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("the result of changing the last scope is on screen", async ({ page }) => {
  const fixture = await installApiFixture(page, {
    consents: granting("pulse"),
  });
  await page.route(
    `${API_ORIGIN}/api/v1/tenants/acme/me/consents/pulse/withdraw`,
    (route) =>
      route.fulfill({
        headers: {
          "access-control-allow-credentials": "true",
          "access-control-allow-origin": APP_ORIGIN,
        },
        json: { changed: true },
      }),
  );
  await page.goto("/settings/consents");

  await page.getByRole("button", { name: "Withdraw weekly pulse" }).click();
  await page.getByRole("button", { name: "Confirm withdrawal" }).click();

  const result = page.getByTestId("result-pulse");
  await expect(result).toContainText("deleted immediately");
  await expect(result).toBeInViewport({ ratio: 1 });
  await expect(
    page.getByRole("checkbox", { name: /Weekly pulse/ }),
  ).toBeFocused();
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("a failed refresh keeps the saved state and offers Retry", async ({
  page,
}) => {
  const fixture = await installApiFixture(page);
  const cors = {
    "access-control-allow-credentials": "true",
    "access-control-allow-origin": APP_ORIGIN,
  };
  let loads = 0;
  let posts = 0;
  await page.route(`${API_ORIGIN}/api/v1/tenants/acme/me/consents`, (route) => {
    loads += 1;
    if (loads === 2) {
      return route.fulfill({
        status: 500,
        headers: cors,
        json: { detail: "down" },
      });
    }
    return route.fulfill({
      headers: cors,
      json: granting(...(loads === 1 ? ["ai_signal"] : [])).body,
    });
  });
  await page.route(
    `${API_ORIGIN}/api/v1/tenants/acme/me/consents/ai_signal/withdraw`,
    (route) => {
      posts += 1;
      return route.fulfill({
        headers: cors,
        json: { changed: true, rules_error: "boom" },
      });
    },
  );
  await page.goto("/settings/consents");

  const box = page.getByRole("checkbox", { name: /AI assistance labels/ });
  await box.click();

  const result = page.getByTestId("result-ai_signal");
  const retry = page.getByRole("button", { name: "Retry" });
  await expect(retry).toBeVisible();
  await expect(box).not.toBeChecked();
  await expect(result).toContainText("Findings could not be checked again");
  await expect(result).toBeInViewport({ ratio: 1 });
  expect(posts).toBe(1);

  await retry.click();
  await expect(retry).toBeHidden();
  await expect(box).toBeFocused();
  await expect(result).toContainText("Findings could not be checked again");
  expect([loads, posts]).toEqual([3, 1]);
  expect(fixture.unexpectedRequests).toEqual([]);
});
