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

test("one press on Ingestion asks first and sends nothing", async ({
  page,
}) => {
  // The fixture records every POST as unexpected.
  const fixture = await installApiFixture(page, {
    consents: granting("ingestion"),
  });
  await page.goto("/settings/consents");

  await page.getByRole("checkbox", { name: /Ingestion/ }).click();

  await expect(
    page.getByRole("group", { name: "Withdraw ingestion consent?" }),
  ).toBeInViewport();
  await expect(page.getByRole("checkbox", { name: /Ingestion/ })).toBeChecked();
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

  await page.getByRole("button", { name: "Withdraw pulse survey" }).click();
  await page.getByRole("button", { name: "Confirm withdrawal" }).click();

  const result = page.getByTestId("result-pulse");
  await expect(result).toContainText("deleted immediately");
  await expect(result).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("checkbox", { name: /Pulse/ })).toBeFocused();
  expect(fixture.unexpectedRequests).toEqual([]);
});
