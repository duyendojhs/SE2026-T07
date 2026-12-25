// Pages outside the signed-in route list, and states that need a press first.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { installPagesFixture } from "./fixtures/pages";

const VIEWPORTS = [
  { width: 390, height: 844 },
  { width: 1366, height: 768 },
];

interface Case {
  name: string;
  path: string;
  /** Brings the page into the state under test and shows that it is there. */
  arrive: (page: Page) => Promise<void>;
  /** Only where the state exists. */
  phoneOnly?: boolean;
}

const heading = (page: Page) =>
  expect(page.getByRole("heading", { level: 1 })).toBeVisible();

const CASES: Case[] = [
  ...[
    "/login",
    "/privacy",
    "/transparency",
    "/install",
    "/not-authorized",
    "/no-such-page",
  ].map((path) => ({
    name: path,
    path,
    arrive: async (page: Page) => {
      await heading(page);
      await expect(page.getByText(/^(Loading|Checking) /)).toHaveCount(0);
    },
  })),
  {
    name: "the graph's network view",
    path: "/collaboration-graph",
    arrive: async (page) => {
      const toggle = page.locator('[aria-controls="network-view"]');
      await toggle.click();
      await expect(toggle).toHaveAttribute("aria-expanded", "true");
    },
  },
  {
    name: "the coaching forms",
    path: "/coaching",
    arrive: async (page) => {
      // The account menu in the page header has aria-controls; the two form
      // toggles do not.
      const closed = page
        .getByRole("main")
        .locator('[aria-expanded="false"]:not([aria-controls])');
      await expect(closed).toHaveCount(2);
      await closed.first().click();
      await closed.first().click();
      await expect(closed).toHaveCount(0);
    },
  },
  {
    name: "the cookie dialog",
    path: "/",
    arrive: async (page) => {
      await page.getByRole("button", { name: "Privacy & Cookies" }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
    },
  },
  {
    name: "the withdrawal confirmation",
    path: "/settings/consents",
    arrive: async (page) => {
      // The fourth scope, weekly pulse, is granted and asks before it goes.
      await page.getByRole("checkbox").nth(3).click();
      await expect(
        page.getByRole("group", { name: /^Withdraw / }),
      ).toBeVisible();
    },
  },
  {
    name: "the numbers behind the Overview charts",
    path: "/",
    phoneOnly: true,
    arrive: async (page) => {
      const show = page.getByRole("button", { name: "Show numbers" });
      await expect(show).toHaveCount(2);
      await show.first().click();
      await show.first().click();
      await expect(show).toHaveCount(0);
    },
  },
];

for (const { name, path, arrive, phoneOnly } of CASES) {
  for (const viewport of phoneOnly ? [VIEWPORTS[0]] : VIEWPORTS) {
    test(`${name} at ${viewport.width}x${viewport.height}`, async ({
      page,
    }) => {
      await page.setViewportSize(viewport);
      const fixture = await installPagesFixture(page);
      await page.goto(path);
      await arrive(page);

      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(viewport.width);
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(
        violations
          .filter(({ impact }) => impact === "serious" || impact === "critical")
          .map(
            ({ id, nodes }) => `${id}: ${nodes.map((n) => n.target).join(" ")}`,
          ),
      ).toEqual([]);
      expect(fixture.unexpectedRequests).toEqual([]);
    });
  }
}

test("the numbers table shows on a phone only", async ({ page }) => {
  await page.setViewportSize(VIEWPORTS[0]);
  const fixture = await installPagesFixture(page);
  await page.goto("/");
  const show = page.getByRole("button", { name: "Show numbers" }).first();
  // Screen-reader-only content still counts as visible: measure its box.
  const box = page.locator(
    `[id="${await show.getAttribute("aria-controls")}"]`,
  );
  const width = async () => (await box.boundingBox())!.width;
  expect(await width()).toBeLessThanOrEqual(1);
  await show.click();
  await expect.poll(width).toBeGreaterThan(200);
  await page.setViewportSize(VIEWPORTS[1]);
  await expect.poll(width).toBeLessThanOrEqual(1);
  await expect(page.getByRole("button", { name: "Hide numbers" })).toBeHidden();
  expect(fixture.unexpectedRequests).toEqual([]);
});
