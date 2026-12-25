import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN, ME_READY } from "./fixtures/api";
import { installPagesFixture } from "./fixtures/pages";

const headers = {
  "access-control-allow-credentials": "true",
  "access-control-allow-origin": APP_ORIGIN,
};

type Answer = "ready" | "signed-out" | "unreachable" | "no-workspace";

/** /me as the test says, with the answer held back until `release`. */
async function open(page: Page, first: Answer) {
  const fixture = await installPagesFixture(page);
  const session = { answer: first, asked: 0 };
  let release: () => void = () => {};
  let held: Promise<void> = Promise.resolve();
  const hold = () => {
    held = new Promise<void>((resolve) => (release = resolve));
  };
  await page.route(`${API_ORIGIN}/api/v1/auth/mode`, (route) =>
    route.fulfill({ headers, json: { demo_mode: false } }),
  );
  await page.route(`${API_ORIGIN}/api/v1/me`, async (route) => {
    session.asked += 1;
    await held;
    if (session.answer === "unreachable") return route.abort();
    if (session.answer === "signed-out") {
      return route.fulfill({ status: 401, headers, json: { detail: "out" } });
    }
    return route.fulfill({
      headers,
      json:
        session.answer === "no-workspace"
          ? { ...ME_READY, authorized: false, tenant_slug: null }
          : ME_READY,
    });
  });
  // Records, from the first paint, whether any part of the frame appeared.
  await page.addInitScript(() => {
    const seen = window as unknown as { frameSeen: boolean };
    seen.frameSeen = false;
    new MutationObserver(() => {
      if (
        location.pathname === "/" &&
        document.querySelector("aside, footer, .app-content, #overview-title")
      ) {
        seen.frameSeen = true;
      }
    }).observe(document, { childList: true, subtree: true });
  });
  return { fixture, session, hold, release: () => release() };
}

const frameSeen = (page: Page) =>
  page.evaluate(() => (window as unknown as { frameSeen: boolean }).frameSeen);
const signIn = (page: Page) =>
  page.getByRole("heading", { name: "Sign in", exact: true });
const overview = (page: Page) =>
  page.getByRole("heading", { name: "Overview", level: 1 });
const navLink = (page: Page, name: string) =>
  page.locator("aside").getByRole("link", { name, exact: true });

test("the server's HTML of / has no frame", async ({ request }) => {
  const html = await (await request.get("/")).text();
  expect(html).not.toContain("<aside");
  expect(html).not.toContain("<footer");
  expect(html).not.toContain(">Overview<");
  expect(html).toContain('role="status"');
});

for (const viewport of [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
]) {
  test(`a slow 401 at ${viewport.width}px shows a neutral screen, then /login`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    const { fixture, session, hold, release } = await open(page, "signed-out");
    hold();
    await page.goto("/");
    const status = page.getByRole("status");
    await expect(status).toHaveText("Loading");
    await expect(page.locator("aside, footer, nav")).toHaveCount(0);
    const results = await new AxeBuilder({ page }).analyze();
    expect(
      results.violations
        .filter((v) => v.impact === "serious" || v.impact === "critical")
        .map((v) => v.id),
    ).toEqual([]);

    release();
    await expect(page).toHaveURL(/\/login$/);
    await expect(signIn(page)).toBeVisible();
    expect(await frameSeen(page)).toBe(false);
    await page.waitForLoadState("networkidle");
    expect(session.asked).toBe(1);
    expect(fixture.unexpectedRequests).toEqual([]);
  });
}

test("the address is replaced: Back does not bounce", async ({ page }) => {
  await open(page, "signed-out");
  await page.goto("/privacy");
  await page.goto("/");
  await expect(signIn(page)).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/\/privacy$/);
  await page.waitForLoadState("networkidle");
  await expect(page).toHaveURL(/\/privacy$/);
});

test("a slow 200 goes from the neutral screen to Overview", async ({
  page,
}) => {
  const { hold, release } = await open(page, "ready");
  hold();
  await page.goto("/");
  await expect(page.getByRole("status")).toHaveText("Loading");
  await expect(page.locator("aside, footer")).toHaveCount(0);
  release();
  await expect(overview(page)).toBeVisible();
  await expect(page.locator("aside")).toBeVisible();
  await expect(page).toHaveURL(`${APP_ORIGIN}/`);
});

test("moving to / keeps the frame and the collapsed sidebar", async ({
  page,
}) => {
  const { hold, release } = await open(page, "ready");
  await page.goto("/progress");
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await page.locator("aside").evaluate((node) => {
    node.dataset.same = "yes";
  });
  hold();
  await navLink(page, "Overview").click();
  await expect(page).toHaveURL(`${APP_ORIGIN}/`);
  await expect(overview(page)).toBeVisible();
  await expect(page.locator("aside")).toHaveAttribute("data-same", "yes");
  await expect(page.locator("aside")).toHaveCSS("width", "58px");
  release();
});

test("an ended session leads to /login on the next visit to /", async ({
  page,
}) => {
  const { session } = await open(page, "ready");
  await page.goto("/");
  await expect(overview(page)).toBeVisible();
  await navLink(page, "Progress").click();
  await expect(page).toHaveURL(/\/progress$/);
  session.answer = "signed-out";
  await navLink(page, "Overview").click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(signIn(page)).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/\/progress$/);
});

test("signed out on another page, Overview goes to /login without its frame", async ({
  page,
}) => {
  const { hold, release } = await open(page, "signed-out");
  await page.goto("/progress");
  await expect(
    page.getByRole("heading", { name: "Sign in required" }),
  ).toBeVisible();
  hold();
  await navLink(page, "Overview").click();
  await expect(page.getByRole("status")).toHaveText("Loading");
  await expect(page.locator("aside, footer")).toHaveCount(0);
  release();
  await expect(signIn(page)).toBeVisible();
});

test("an unreachable server does not look signed out, and Retry works", async ({
  page,
}) => {
  const { session, hold, release } = await open(page, "unreachable");
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Workspace unavailable" }),
  ).toBeVisible();
  await expect(page).toHaveURL(`${APP_ORIGIN}/`);
  const retry = page.getByRole("button", { name: "Retry" });
  hold();
  await retry.focus();
  await page.keyboard.press("Enter");
  // The frame stays during a retry, so the button keeps the focus.
  await expect(retry).toBeFocused();
  session.answer = "ready";
  release();
  await expect(overview(page)).toBeVisible();
  await expect(page).toHaveURL(`${APP_ORIGIN}/`);
});

test("an account without a workspace stays on /", async ({ page }) => {
  await open(page, "no-workspace");
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "No workspace authorized" }),
  ).toBeVisible();
  await expect(page).toHaveURL(`${APP_ORIGIN}/`);
});
