import { expect, test } from "@playwright/test";
import { API_ORIGIN } from "./fixtures/api";
import { installPagesFixture } from "./fixtures/pages";
import { loadRoute, ROUTES } from "./fixtures/routes";

test("loadRoute does not return while a late panel is loading", async ({
  page,
}) => {
  const overview = ROUTES.find((route) => route.path === "/")!;
  await installPagesFixture(page);
  // Never answered: the sync panel loads after the data that `ready` shows.
  await page.route(`${API_ORIGIN}/api/v1/tenants/acme/repos`, () => {});

  await expect(loadRoute(page, overview)).rejects.toThrow(/toHaveCount/);

  await expect(overview.ready(page)).toBeVisible();
  await expect(page.getByText("Loading repository sync…")).toBeVisible();
});
