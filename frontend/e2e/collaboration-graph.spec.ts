import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN } from "./fixtures/api";
import { CORS, installPagesFixture } from "./fixtures/pages";

const TENANT = `${API_ORIGIN}/api/v1/tenants/acme`;

async function openGraph(
  page: Page,
  logins: string[],
  width: number,
  modules: string[] = [],
) {
  await installPagesFixture(page);
  const members = logins.map((label) => ({
    id: `member:${label}`,
    kind: "member",
    label,
  }));
  await page.route(`${TENANT}/collaboration-graph`, (route) =>
    route.fulfill({
      headers: CORS,
      json: {
        nodes: [
          ...members,
          ...modules.map((label) => ({
            id: `module:${label}`,
            kind: "module",
            label,
          })),
        ],
        edges: [
          ...members.map((member, index) => ({
            source: member.id,
            target: members[(index + 1) % members.length].id,
            kind: "review",
            count: index + 1,
          })),
          // Each module changes with the next one.
          ...modules.slice(1).map((label, index) => ({
            source: `module:${modules[index]}`,
            target: `module:${label}`,
            kind: "co_change",
            count: 2,
          })),
        ],
      },
    }),
  );
  await page.setViewportSize({ width, height: 844 });
  await page.goto("/collaboration-graph");
}

const team = (size: number) =>
  Array.from({ length: size }, (_, index) => `student-${index}-fixture`);

const overflow = (page: Page) =>
  page.evaluate(
    () =>
      document.documentElement.scrollWidth -
      document.documentElement.clientWidth,
  );

for (const size of [10, 30]) {
  test(`a team of ${size} does not make the page scroll sideways`, async ({
    page,
  }) => {
    for (const width of [390, 768, 1024]) {
      await openGraph(page, team(size), width);
      await expect(
        page.getByRole("region", { name: "Who reviews whom" }),
      ).toBeVisible();
      expect(await overflow(page), `${width}px`).toBe(0);
    }
  });
}

test("the relationships table scrolls by keyboard while it overflows", async ({
  page,
}) => {
  // A directory name without a place to wrap makes the table wider than its box.
  const modules = [0, 1].map(
    (n) => `${"longtopleveldirectory_".repeat(3)}${n}`,
  );
  await openGraph(page, team(6), 1024, modules);
  await page.getByRole("button", { name: "Show network graph" }).click();
  const box = page.getByRole("region", { name: "Relationships" });
  await expect(box).toBeVisible();
  expect(
    await box.evaluate((node) => node.scrollWidth - node.clientWidth),
  ).toBeGreaterThan(0);

  await box.focus();
  await page.keyboard.press("ArrowRight");
  await expect
    .poll(() => box.evaluate((node) => node.scrollLeft))
    .toBeGreaterThan(0);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  expect(await overflow(page)).toBe(0);
});

test("the consent link of an empty graph is at least 24 px high", async ({
  page,
}) => {
  await openGraph(page, [], 390);
  const box = await page
    .getByRole("link", { name: "Open consent settings" })
    .boundingBox();
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(24);
});

const LONG = [
  "binh-fixture-with-a-long-login",
  "a-very-long-github-login-of-39-chars-xx",
];

const reviewTable = (page: Page) =>
  page.getByRole("table", { name: "Reviews by author and reviewer" });
const reviewBox = (page: Page) =>
  page.getByRole("region", { name: "Who reviews whom" });
const hidden = (page: Page) =>
  reviewBox(page).evaluate((box) => box.scrollWidth - box.clientWidth);

for (const size of [4, 5, 6, 12]) {
  for (const kind of ["short", "long"] as const) {
    test(`the review table shows all of ${size} members with ${kind} names`, async ({
      page,
    }) => {
      const logins = team(size);
      if (kind === "long") logins.splice(0, 2, ...LONG);
      for (const width of [1440, 1366, 1024]) {
        await openGraph(page, logins, width);
        await expect(reviewTable(page)).toBeVisible();
        expect(await hidden(page), `${width}px`).toBeLessThanOrEqual(0);
        const widths = await reviewTable(page)
          .locator("thead th")
          .evaluateAll((cells) =>
            cells.slice(1).map((cell) => cell.getBoundingClientRect().width),
          );
        expect(Math.max(...widths) - Math.min(...widths)).toBeLessThanOrEqual(
          1,
        );
        // One line each, upright or not: a broken name would take two.
        const lines = await reviewTable(page)
          .locator("[data-name]")
          .evaluateAll((names) =>
            names.map((name) => {
              const { width, height } = name.getBoundingClientRect();
              return Math.min(width, height) < 24;
            }),
          );
        expect(lines).toEqual(Array(size * 2).fill(true));
        await expect(page.getByText(/Scroll sideways/)).toHaveCount(0);
        expect(await overflow(page)).toBe(0);
      }
    });
  }
}

test("a review table that cannot fit says that it scrolls", async ({
  page,
}) => {
  await openGraph(page, team(30), 390);
  await expect(reviewTable(page)).toBeVisible();
  expect(await hidden(page)).toBeGreaterThan(0);
  await expect(
    page.getByText("Scroll sideways to see all reviewers."),
  ).toBeVisible();
  expect(await overflow(page)).toBe(0);
});

test("the consent link keeps the app loaded and the chips have a clear border", async ({
  page,
}) => {
  await openGraph(page, team(3), 1024);
  await page.getByRole("button", { name: "Show network graph" }).click();
  const chip = page.getByRole("button", {
    name: "student-0-fixture",
    exact: true,
  });
  // --control-border, 3.5:1 against the surface.
  await expect(chip).toHaveCSS("border-top-color", "rgb(124, 138, 160)");

  await openGraph(page, [], 1024);
  await page.evaluate(() => Object.assign(window, { kept: true }));
  await page.getByRole("link", { name: "Open consent settings" }).click();
  await expect(page).toHaveURL(/\/settings\/consents$/);
  expect(await page.evaluate(() => "kept" in window)).toBe(true);
});

for (const [shape, modules] of [
  ["members only", [] as string[]],
  ["members and modules", ["src/api", "src/ui"]],
] as const) {
  test(`names in the drawing stay readable on a phone, ${shape}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await openGraph(page, team(3), 390, [...modules]);
    await page.getByRole("button", { name: "Show network graph" }).click();
    const box = page.getByRole("region", { name: "Network drawing" });
    const smallest = await box.locator("svg text").evaluateAll((texts) =>
      Math.min(
        ...texts.map((text) => {
          const svg = (text as SVGTextElement).ownerSVGElement!;
          return Number(text.getAttribute("font-size")) * svg.getScreenCTM()!.a;
        }),
      ),
    );
    expect(smallest).toBeGreaterThanOrEqual(11);
    // The box scrolls, from the keyboard too; the page does not.
    await box.focus();
    await page.keyboard.press("ArrowRight");
    await expect
      .poll(() => box.evaluate((node) => node.scrollLeft))
      .toBeGreaterThan(0);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - innerWidth,
      ),
    ).toBeLessThanOrEqual(0);
  });
}

const card = (page: Page) =>
  page.getByRole("heading", { name: "Who reviews whom?" }).locator("..");
const upright = (page: Page) =>
  reviewTable(page)
    .locator("thead [data-name]")
    .evaluateAll((names) =>
      names.map(
        (name) => getComputedStyle(name).writingMode !== "horizontal-tb",
      ),
    );

/** The table takes the whole box, and its reviewer columns are equal. */
async function expectFilled(page: Page) {
  // Polled: the sidebar widens over a short transition.
  await expect
    .poll(async () => {
      const box = await reviewBox(page).evaluate((node) => node.clientWidth);
      return Math.abs((await reviewTable(page).boundingBox())!.width - box);
    })
    .toBeLessThanOrEqual(2);
  const widths = await reviewTable(page)
    .locator("thead th")
    .evaluateAll((cells) =>
      cells.slice(1).map((cell) => cell.getBoundingClientRect().width),
    );
  expect(Math.max(...widths) - Math.min(...widths)).toBeLessThanOrEqual(1);
}

test("names stand level while every one fits, and the table fills its card", async ({
  page,
}) => {
  await openGraph(page, ["an-dev", "binh-dev", "chi-dev", "dung-dev"], 1440);
  await expect(reviewTable(page)).toBeVisible();
  await expect.poll(() => upright(page)).toEqual(Array(4).fill(false));
  await expectFilled(page);
  const cell = (await reviewTable(page)
    .locator("tbody td")
    .first()
    .boundingBox())!;
  expect(cell.height).toBeGreaterThanOrEqual(44);
  expect(cell.height).toBeLessThanOrEqual(48);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test("names stand upright, all of them, when one does not fit", async ({
  page,
}) => {
  await openGraph(page, team(8), 1440);
  await expect(reviewTable(page)).toBeVisible();
  expect(await upright(page)).toEqual(Array(8).fill(true));
  expect(await hidden(page)).toBeLessThanOrEqual(0);
  await expectFilled(page);
});

test("the names turn when the sidebar makes room, and back", async ({
  page,
}) => {
  // Between the two: level only without the sidebar.
  const logins = team(5).map((login) => login.replace("-fixture", ""));
  await openGraph(page, logins, 1280);
  await expect(reviewTable(page)).toBeVisible();
  await expect.poll(() => upright(page)).toEqual(Array(5).fill(true));
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await expect.poll(() => upright(page)).toEqual(Array(5).fill(false));
  await expectFilled(page);
  await page.getByRole("button", { name: "Expand sidebar" }).click();
  await expect.poll(() => upright(page)).toEqual(Array(5).fill(true));
  await expectFilled(page);
});

test("four members fit a phone without scrolling", async ({ page }) => {
  await openGraph(page, team(4), 390);
  await expect(reviewTable(page)).toBeVisible();
  expect(await hidden(page)).toBeLessThanOrEqual(0);
  await expectFilled(page);
  expect(await overflow(page)).toBe(0);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test("the review card stays in view beside a long module list, if it fits", async ({
  page,
}) => {
  await openGraph(page, team(4), 1440);
  const modules = Array.from({ length: 24 }, (_, index) => ({
    module: `src/part${index}`,
    author_count: 2,
    review_count: 3,
    pr_count: 4,
    members: {},
  }));
  await page.route(`${TENANT}/readiness-map`, (route) =>
    route.fulfill({ headers: CORS, json: { enabled: true, modules } }),
  );
  await page.reload();
  await expect(reviewTable(page)).toBeVisible();
  const top = async () => (await card(page).boundingBox())!.y;
  await page.evaluate(() => window.scrollTo(0, 700));
  await expect.poll(top).toBe(24);

  // Too low a window: the card scrolls away like everything else.
  await page.setViewportSize({ width: 1440, height: 300 });
  await expect.poll(top).toBeLessThan(0);
});
