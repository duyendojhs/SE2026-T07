import { expect, type Page } from "@playwright/test";

export const ROUTES = [
  { name: "Overview", path: "/", heading: /^Overview$/ },
  { name: "Progress", path: "/progress", heading: /Last 4 weeks/ },
  {
    name: "Consents",
    path: "/settings/consents",
    heading: /^Consents$/,
  },
] as const;

export type UiRoute = (typeof ROUTES)[number];

export async function loadRoute(page: Page, route: UiRoute): Promise<void> {
  await page.goto(route.path);
  await expect(
    page.getByRole("heading", { name: route.heading }),
  ).toBeVisible();
  if (route.path === "/") {
    await expect(page.getByTestId("kpi-prs_awaiting_review")).toBeVisible();
  } else if (route.path === "/progress") {
    await expect(page.getByTestId("weekly-progress-table")).toBeVisible();
  } else {
    await expect(page.getByRole("checkbox")).toHaveCount(4);
  }
}
