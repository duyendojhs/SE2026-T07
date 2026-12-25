import { readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { FINDING, installPagesFixture } from "./fixtures/pages";
import { LOADING_MESSAGE } from "./fixtures/routes";

// Read from the source tree so that a new page is covered without editing this.
const APP_DIR = join(__dirname, "..", "src", "app");
const ROUTES = readdirSync(APP_DIR, { recursive: true, encoding: "utf8" })
  .map((file) => file.split(/[\\/]/))
  .filter((parts) => parts.at(-1) === "page.tsx")
  .map((parts) => parts.slice(0, -1).filter((part) => !part.startsWith("(")))
  .map((parts) => `/${parts.join("/").replace(/\[[^/]+\]/g, "placeholder")}`)
  .sort();

// What only a page that rendered its own data can show. A page missing here
// still gets every other check below.
const CONTENT: Record<
  string,
  [string, (page: Page) => ReturnType<Page["locator"]>]
> = {
  "/": ["Overview", (p) => p.getByTestId("kpi-prs_awaiting_review")],
  "/coaching": ["Coaching", (p) => p.getByTestId("active-agreements")],
  "/collaboration-graph": [
    "Collaboration graph",
    (p) => p.getByRole("heading", { name: "Network view", exact: true }),
  ],
  "/contribution-map": [
    "Contribution map",
    (p) => p.getByRole("rowheader", { name: "an-fixture" }),
  ],
  "/findings": [
    "Findings",
    (p) => p.getByRole("link", { name: new RegExp(`^${FINDING.title}`) }),
  ],
  "/findings/placeholder": [
    "Finding detail",
    (p) => p.getByRole("heading", { name: FINDING.title, exact: true }),
  ],
  "/install": [
    "Install the GitHub App",
    (p) => p.getByRole("link", { name: "Install GitHub App" }),
  ],
  "/login": [
    "Sign in",
    (p) => p.getByRole("link", { name: "Sign in with GitHub" }),
  ],
  "/not-authorized": [
    "Not authorized",
    (p) => p.getByRole("link", { name: "Sign in again" }),
  ],
  "/privacy": [
    "Privacy",
    (p) => p.getByRole("article", { name: "Privacy statement" }),
  ],
  "/progress": ["Progress", (p) => p.getByTestId("weekly-progress-table")],
  "/pulse": [
    "Weekly pulse",
    (p) => p.getByRole("button", { name: "Submit weekly pulse" }),
  ],
  "/settings/consents": ["Consents", (p) => p.getByRole("checkbox").nth(3)],
  "/transparency": ["Transparency", (p) => p.getByTestId("audit-verdict")],
  "/weekly-summary": ["Weekly summary", (p) => p.getByTestId("summary-text")],
};

function assertRouteContentCoverage(
  routes: readonly string[],
  content: Readonly<Record<string, unknown>>,
): void {
  const missing = routes.filter((route) => !Object.hasOwn(content, route));
  if (missing.length > 0) {
    throw new Error(
      `Routes missing explicit content contracts: ${missing.join(", ")}`,
    );
  }
}

test("every page answers 200", async ({ request }) => {
  expect(ROUTES.length).toBeGreaterThan(0);
  for (const route of ROUTES) {
    const response = await request.get(route);
    expect.soft(response.status(), `status of ${route}`).toBe(200);
  }
});

test("every discovered page has an explicit content contract", () => {
  expect(Object.keys(CONTENT).sort()).toEqual(ROUTES);
  assertRouteContentCoverage(ROUTES, CONTENT);
});

test("a newly discovered route without a content contract fails", () => {
  expect(() =>
    assertRouteContentCoverage([...ROUTES, "/new-route"], CONTENT),
  ).toThrow("/new-route");
});

for (const route of ROUTES) {
  test(`${route} shows its content without errors`, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    const fixture = await installPagesFixture(page);
    await page.goto(route);

    const main = page.getByRole("main");
    const [heading, content] = CONTENT[route];
    await expect(
      main.getByRole("heading", { level: 1, name: heading, exact: true }),
    ).toBeVisible();
    await expect(content(page)).toBeVisible();
    await expect(main.getByText(LOADING_MESSAGE)).toHaveCount(0);
    await expect(main.getByRole("alert")).toHaveCount(0);
    expect(errors, `errors on ${route}`).toEqual([]);
    expect(fixture.unexpectedRequests).toEqual([]);
  });
}
