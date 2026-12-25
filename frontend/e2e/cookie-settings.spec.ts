import { expect, test, type Page } from "@playwright/test";
import { installPagesFixture } from "./fixtures/pages";

const KEY = "gpc.sidebar";
const stored = (page: Page) =>
  page.evaluate((key) => localStorage.getItem(key), KEY);
const width = (page: Page) =>
  page.locator("aside").evaluate((e) => e.getBoundingClientRect().width);

function errorsOf(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  return errors;
}

async function open(page: Page) {
  await page.getByRole("button", { name: "Privacy & Cookies" }).click();
  return page.getByRole("dialog", { name: "Privacy & Cookie Settings" });
}

async function ready(page: Page) {
  await expect(
    page.getByRole("heading", { level: 1, name: "Overview" }),
  ).toBeVisible();
  await page.waitForLoadState("networkidle");
}

test("the sidebar is remembered only while allowed", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await installPagesFixture(page);
  const errors = errorsOf(page);
  await page.goto("/");
  await ready(page);
  await page.keyboard.press("Control+b");
  expect(await stored(page)).toBeNull();
  await page.reload();
  await ready(page);
  await expect.poll(() => width(page)).toBe(244);

  let dialog = await open(page);
  await expect(
    dialog.getByRole("checkbox", { name: "Allow" }),
  ).not.toBeChecked();
  await dialog.getByRole("checkbox", { name: "Allow" }).check();
  await dialog.getByRole("button", { name: "Save" }).click();
  await page.keyboard.press("Control+b");
  expect(await stored(page)).toBe("collapsed");

  // Every frame from the first one has the narrow width.
  await page.addInitScript(() => {
    const seen: number[] = [];
    (window as unknown as { widths: number[] }).widths = seen;
    const look = (): void => {
      const aside = document.querySelector("aside");
      if (aside) seen.push(aside.getBoundingClientRect().width);
      requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  });
  await page.reload();
  await ready(page);
  await expect(
    page.getByRole("button", { name: "Expand sidebar" }),
  ).toBeVisible();
  await expect(page.locator("html")).not.toHaveAttribute("data-sidebar");
  const widths = await page.evaluate(
    () => (window as unknown as { widths: number[] }).widths,
  );
  expect([...new Set(widths)]).toEqual([58]);

  dialog = await open(page);
  await dialog.getByRole("checkbox", { name: "Allow" }).uncheck();
  await dialog.getByRole("button", { name: "Save" }).click();
  expect(await stored(page)).toBeNull();
  await page.reload();
  await ready(page);
  await expect.poll(() => width(page)).toBe(244);
  expect(errors).toEqual([]);
});

test("the stored width holds before any script of the app runs", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await installPagesFixture(page);
  await page.addInitScript(
    (key) => localStorage.setItem(key, "collapsed"),
    KEY,
  );
  await page.route("**/_next/static/**/*.js", (route) => route.abort());
  // Not "/": there the server draws no frame until the browser knows who asks.
  await page.goto("/progress");
  expect(await width(page)).toBe(58);
  await expect(page.locator("aside > *")).toBeHidden();
});

test("blocked storage leaves the page working", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await installPagesFixture(page);
  await page.addInitScript(() => {
    Object.defineProperty(window, "localStorage", {
      get: () => {
        throw new DOMException("blocked", "SecurityError");
      },
    });
  });
  const errors = errorsOf(page);
  await page.goto("/");
  await ready(page);
  await page.keyboard.press("Control+b");
  await expect.poll(() => width(page)).toBe(58);
  const dialog = await open(page);
  await expect(dialog.getByRole("checkbox", { name: "Allow" })).toBeDisabled();
  await expect(dialog.getByRole("alert")).toContainText("does not allow");
  expect(errors).toEqual([]);
});

test("the dialog works by keyboard and survives a drag across its edge", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await installPagesFixture(page);
  await page.goto("/");
  await ready(page);
  const opener = page.getByRole("button", { name: "Privacy & Cookies" });
  await opener.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  const box = (await dialog.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  await page.mouse.move(box.x + box.width / 2, box.y + 30);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2, 2);
  await page.mouse.up();
  await expect(dialog).toBeVisible();
  for (let i = 0; i < 20; i += 1) {
    await page.keyboard.press("Tab");
    if (
      await dialog
        .getByRole("checkbox", { name: "Allow" })
        .evaluate((e) => e === document.activeElement)
    )
      break;
  }
  await page.keyboard.press("Space");
  await expect(dialog.getByRole("checkbox", { name: "Allow" })).toBeChecked();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(opener).toBeFocused();
  expect(await stored(page)).toBeNull();
});
