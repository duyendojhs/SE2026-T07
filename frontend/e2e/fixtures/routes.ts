import { expect, type Locator, type Page } from "@playwright/test";
import { FINDING } from "./pages";

interface UiRouteSpec {
  name: string;
  path: string;
  heading: RegExp;
  /** Shows that the page rendered its data, not only its frame. */
  ready: (page: Page) => Locator;
}

export const ROUTES: readonly UiRouteSpec[] = [
  {
    name: "Overview",
    path: "/",
    heading: /^Overview$/,
    ready: (p) => p.getByTestId("kpi-prs_awaiting_review"),
  },
  {
    name: "Progress",
    path: "/progress",
    heading: /Last 4 weeks/,
    ready: (p) => p.getByTestId("weekly-progress-table"),
  },
  {
    name: "Consents",
    path: "/settings/consents",
    heading: /^Consents$/,
    ready: (p) => p.getByRole("checkbox").nth(3),
  },
  {
    name: "Pulse",
    path: "/pulse",
    heading: /^Weekly pulse$/,
    ready: (p) => p.getByRole("button", { name: "Submit weekly pulse" }),
  },
  {
    name: "Coaching",
    path: "/coaching",
    heading: /^Coaching$/,
    ready: (p) => p.getByRole("button", { name: "Check 21-day effect" }),
  },
  {
    name: "Findings",
    path: "/findings",
    heading: /^Findings$/,
    ready: (p) =>
      p.getByRole("link", { name: new RegExp(`^${FINDING.title}`) }),
  },
  {
    name: "Finding detail",
    path: `/findings/${FINDING.id}`,
    heading: /^Finding detail$/,
    ready: (p) => p.getByRole("button", { name: "Acknowledge finding" }),
  },
  {
    name: "Weekly summary",
    path: "/weekly-summary",
    heading: /^Weekly summary$/,
    ready: (p) => p.getByTestId("citations-list"),
  },
  {
    name: "Contribution map",
    path: "/contribution-map",
    heading: /^Contribution map$/,
    ready: (p) => p.getByRole("region", { name: "Contribution map" }),
  },
  {
    name: "Collaboration graph",
    path: "/collaboration-graph",
    heading: /^Collaboration graph$/,
    ready: (p) =>
      p.getByRole("heading", { name: "Module readiness", exact: true }),
  },
];

export type UiRoute = (typeof ROUTES)[number];

/** How every panel words the message it shows while its data is on the way. */
export const LOADING_MESSAGE = /^(Loading|Checking|Verifying) /;

export async function loadRoute(page: Page, route: UiRoute): Promise<void> {
  await page.goto(route.path);
  await expect(
    page.getByRole("heading", { name: route.heading }),
  ).toBeVisible();
  await expect(route.ready(page)).toBeVisible();
  // Other panels of the page load on their own and can finish after `ready`.
  await expect(page.getByRole("main").getByText(LOADING_MESSAGE)).toHaveCount(
    0,
  );
}
