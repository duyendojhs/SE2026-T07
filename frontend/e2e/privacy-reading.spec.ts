import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { installApiFixture } from "./fixtures/api";

async function open(page: Page, width: number, hash = "") {
  await installApiFixture(page);
  await page.setViewportSize({ width, height: 900 });
  await page.goto(`/privacy${hash}`);
}

const contents = (page: Page) =>
  page.getByRole("navigation", { name: "Contents" });
const current = (page: Page) => contents(page).locator("[aria-current]");
const heading = (page: Page, number: number) =>
  page.getByRole("heading", { level: 2, name: new RegExp(`^${number}\\.`) });
const reach = (page: Page, number: number) =>
  heading(page, number).evaluate((node) => node.scrollIntoView());

test("marks the section being read", async ({ page }) => {
  await open(page, 1440);
  await expect(current(page)).toHaveText(/^1\./);

  await reach(page, 4);
  await expect(current(page)).toHaveText(/^4\./);
  // It stays in view while the text scrolls.
  await expect(contents(page)).toBeInViewport({ ratio: 1 });

  await page.evaluate(() => scrollTo(0, document.body.scrollHeight));
  await expect(current(page)).toHaveText(/^9\./);
  await expect(contents(page)).toBeInViewport();
});

test("is right after a jump and after a reload with a hash", async ({
  page,
}) => {
  await open(page, 1440);
  await contents(page).getByRole("link", { name: /^7\./ }).click();
  await expect(current(page)).toHaveText(/^7\./);
  await expect(heading(page, 7)).toBeInViewport();

  await page.reload();
  await expect(current(page)).toHaveText(/^7\./);

  // A jump near the end, where the page cannot scroll any further.
  await page.setViewportSize({ width: 1440, height: 1600 });
  await contents(page).getByRole("link", { name: /^8\./ }).click();
  await expect(current(page)).toHaveText(/^8\./);
});

for (const width of [320, 390, 768, 1024, 1280, 1440]) {
  test(`no sideways scroll at ${width}px`, async ({ page }) => {
    await open(page, width);
    await expect(contents(page)).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth - innerWidth,
      ),
    ).toBeLessThanOrEqual(0);
    const region = page.getByRole("region", { name: /Consent scopes/ });
    expect(
      await region.evaluate((node) => node.scrollWidth - node.clientWidth),
    ).toBeLessThanOrEqual(0);
    for (const link of await contents(page).getByRole("link").all()) {
      expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(
        width < 640 ? 40 : 24,
      );
    }
  });
}

test("keeps a line at 92 characters or fewer at 1440px", async ({ page }) => {
  await open(page, 1440);
  const longest = await page
    .getByRole("article", { name: "Privacy statement" })
    .evaluate((article) => {
      let most = 0;
      for (const block of article.querySelectorAll("p, li, td")) {
        if (block.querySelector("p, li")) continue;
        const lines = new Map<number, number>();
        const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
        const range = document.createRange();
        for (let node; (node = walker.nextNode());) {
          if (node.parentElement!.closest("[data-cell-label], .sr-only"))
            continue;
          for (let i = 0; i < node.textContent!.length; i += 1) {
            range.setStart(node, i);
            range.setEnd(node, i + 1);
            const box = range.getClientRects()[0];
            if (!box || box.width === 0) continue;
            const line = Math.round(box.bottom / 8);
            lines.set(line, (lines.get(line) ?? 0) + 1);
          }
        }
        most = Math.max(most, ...lines.values());
      }
      return most;
    });
  expect(longest).toBeGreaterThan(70);
  expect(longest).toBeLessThanOrEqual(92);
});

for (const width of [1440, 390]) {
  test(`has no automatic accessibility fault at ${width}px`, async ({
    page,
  }) => {
    await open(page, width);
    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(violations).toEqual([]);
  });
}

test("shows all of the text when printed", async ({ page }) => {
  await open(page, 1440);
  await page.emulateMedia({ media: "print" });
  const cut = await page
    .getByRole("article", { name: "Privacy statement" })
    .evaluate(
      (article) =>
        [...article.querySelectorAll("p, li, td")].filter((node) => {
          const style = getComputedStyle(node);
          return (
            style.display === "none" ||
            style.visibility === "hidden" ||
            (node.scrollHeight > node.clientHeight + 1 &&
              style.overflow !== "visible")
          );
        }).length,
    );
  expect(cut).toBe(0);
});

test("lists the contents without a script", async ({ browser }) => {
  const context = await browser.newContext({ javaScriptEnabled: false });
  const page = await context.newPage();
  await page.goto("/privacy");
  await contents(page).getByRole("link", { name: /^7\./ }).click();
  await expect(page).toHaveURL(/#7-retention-deletion$/);
  await expect(heading(page, 7)).toBeInViewport();
  await context.close();
});

const toggle = (page: Page) =>
  page.getByRole("button", { name: "Contents list" });
const list = (page: Page) => contents(page).getByRole("list");

test("marks the right section when scrolling up", async ({ page }) => {
  await open(page, 1440);
  await reach(page, 7);
  await expect(current(page)).toHaveText(/^7\./);
  // Back over the end of section 6, its heading far above the window.
  await page.mouse.move(600, 450);
  await page.mouse.wheel(0, -500);
  await expect(current(page)).toHaveText(/^6\./);
  await reach(page, 3);
  await expect(current(page)).toHaveText(/^3\./);
  await page.mouse.wheel(0, -500);
  await expect(current(page)).toHaveText(/^2\./);
});

test("hides and shows the list, keeping the focus and the place", async ({
  page,
}) => {
  await open(page, 1440);
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "true");
  await expect(list(page)).toBeVisible();

  await reach(page, 5);
  await page.mouse.move(600, 450);
  await page.mouse.wheel(0, 200);
  await expect(current(page)).toHaveText(/^5\./);
  const line = heading(page, 6);
  const before = (await line.boundingBox())!;
  const button = (await toggle(page).boundingBox())!;

  await toggle(page).click();
  await expect(toggle(page)).toHaveAttribute("aria-pressed", "false");
  await expect(toggle(page)).toBeFocused();
  await expect(list(page)).toBeHidden();
  const hidden = (await line.boundingBox())!;
  expect(hidden.y).toBe(before.y);
  expect(hidden.width).toBe(before.width);
  expect(await toggle(page).boundingBox()).toEqual(button);
  // The text stands in the middle of the card.
  const card = (await page
    .getByRole("article", { name: "Privacy statement" })
    .boundingBox())!;
  expect(
    Math.abs(
      hidden.x - card.x - (card.x + card.width - hidden.x - hidden.width),
    ),
  ).toBeLessThanOrEqual(2);

  await reach(page, 7);
  await toggle(page).focus();
  await page.keyboard.press("Enter");
  await expect(toggle(page)).toBeFocused();
  await expect(current(page)).toHaveText(/^7\./);
  await page.keyboard.press("Space");
  await expect(list(page)).toBeHidden();

  // Nothing is stored: every visit opens with the list.
  await page.reload();
  await expect(list(page)).toBeVisible();
});

test("has no button below xl, and the list is always there", async ({
  page,
}) => {
  await open(page, 1024);
  await expect(toggle(page)).toBeHidden();
  await expect(list(page)).toBeVisible();
});

test("has no automatic accessibility fault with the list hidden", async ({
  page,
}) => {
  await open(page, 1440);
  await toggle(page).click();
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations).toEqual([]);
});

const article = (page: Page) =>
  page.getByRole("article", { name: "Privacy statement" });

/** The text column, the contents beside it, and what is left on each side. */
async function pair(page: Page) {
  const card = (await article(page).boundingBox())!;
  const text = (await heading(page, 1).boundingBox())!;
  const beside = (await contents(page).boundingBox())!;
  return {
    gap: beside.x - (text.x + text.width),
    left: text.x - card.x,
    right: card.x + card.width - (beside.x + beside.width),
  };
}

for (const width of [1440, 1536, 1920]) {
  test(`keeps the contents by the text at ${width}px`, async ({ page }) => {
    await open(page, width);
    for (const sidebar of ["open", "collapsed"]) {
      if (sidebar === "collapsed") {
        await page.getByRole("button", { name: "Collapse sidebar" }).click();
        await expect(
          page.getByRole("button", { name: "Expand sidebar" }),
        ).toBeVisible();
        // The page takes the room over a short transition.
        await page.waitForTimeout(400);
      }
      const { gap, left, right } = await pair(page);
      expect(gap, sidebar).toBeCloseTo(64, 0);
      expect(Math.abs(left - right), sidebar).toBeLessThanOrEqual(2);
    }
  });
}

for (const [width, size, section, title] of [
  [1440, 18, 22, 24],
  [390, 16, 22, 24],
] as const) {
  test(`sets the text at ${size}px on a ${width}px screen`, async ({
    page,
  }) => {
    await open(page, width);
    const px = (selector: string) =>
      article(page)
        .locator(selector)
        .first()
        .evaluate((node) => parseFloat(getComputedStyle(node).fontSize));
    for (const block of ["section p", "section li", "td div"]) {
      expect(await px(block), block).toBe(size);
    }
    expect(await px("h2")).toBe(title);
    expect(await px("section h2")).toBe(section);
    expect(await px("td [data-cell-label].block")).toBe(16);
    expect(await px("code")).toBeCloseTo(size * 0.85, 1);
    expect(await px("nav a")).toBe(14);
  });
}

test("gives the entries their room and keeps the hyphenated word whole", async ({
  page,
}) => {
  await open(page, 1440);
  // 17rem. Whether the longest entry then fits one line is the font's matter:
  // it does with Segoe UI, not with the wider fonts of the Linux runner.
  expect((await contents(page).boundingBox())!.width).toBe(272);
  const entry = await contents(page)
    .getByRole("link", { name: /^3\./ })
    .evaluate((link: HTMLElement) => {
      const style = getComputedStyle(link);
      const room = link.clientWidth - parseFloat(style.paddingLeft);
      const height = link.getBoundingClientRect().height;
      link.style.whiteSpace = "nowrap";
      const text = document.createRange();
      text.selectNodeContents(link);
      const need = text.getBoundingClientRect().width;
      const one = link.getBoundingClientRect().height;
      return { room, need, wrapped: height > one };
    });
  // Only the line and its padding are taken from the column.
  expect(entry.room).toBeGreaterThanOrEqual(258);
  // It breaks only when its words are wider than that room.
  expect(entry.wrapped).toBe(entry.need > entry.room);

  await page.setViewportSize({ width: 390, height: 844 });
  const lines = await heading(page, 3).evaluate((node) => {
    const word = [...node.querySelectorAll("span")].find((span) =>
      span.textContent!.includes("opt-in"),
    )!;
    return word.getClientRects().length;
  });
  expect(lines).toBe(1);
});

test("marks the section that fills the window, not the tail above it", async ({
  page,
}) => {
  await open(page, 1440);
  await heading(page, 7).evaluate((node) =>
    window.scrollBy(0, node.getBoundingClientRect().top - 150),
  );
  await expect(current(page)).toHaveText(/^7\./);
});

for (const height of [900, 1600]) {
  test(`marks a short section that was asked for, ${height}px high`, async ({
    page,
  }) => {
    await open(page, 1440);
    await page.setViewportSize({ width: 1440, height });
    await contents(page).getByRole("link", { name: /^8\./ }).click();
    await expect(heading(page, 8)).toBeInViewport();
    await expect(current(page)).toHaveText(/^8\./);
    // Still so after the observer has had its say.
    await page.waitForTimeout(300);
    await expect(current(page)).toHaveText(/^8\./);
  });
}
