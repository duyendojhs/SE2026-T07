import { expect, test, type Locator, type Page } from "@playwright/test";
import { installPagesFixture } from "./fixtures/pages";

async function open(page: Page, width: number, path = "/settings/consents") {
  await page.setViewportSize({ width, height: 844 });
  await installPagesFixture(page);
  await page.goto(path);
}

const style = (locator: Locator, property: string) =>
  locator.evaluate(
    (element, name) => getComputedStyle(element).getPropertyValue(name),
    property,
  );

// --control-border of globals.css.
const CONTROL_BORDER = "rgb(124, 138, 160)";

for (const path of ["/settings/consents", "/login"]) {
  test(`the skip link of ${path} is a visible box, and leaves with focus`, async ({
    page,
  }) => {
    await open(page, 390, path);
    if (path === "/login") {
      await expect(
        page.getByRole("heading", { name: "Sign in", exact: true }),
      ).toBeVisible();
    }
    const skip = page.getByRole("link", { name: "Skip to content" });
    await page.keyboard.press("Tab");
    await expect(skip).toBeFocused();
    expect(await style(skip, "padding-left")).toBe("12px");
    expect(await style(skip, "padding-top")).toBe("8px");
    expect(await style(skip, "border-top-width")).toBe("1px");
    expect(await style(skip, "box-shadow")).not.toBe("none");
    await page.keyboard.press("Tab");
    expect((await skip.boundingBox())!.width).toBeLessThanOrEqual(1);
  });
}

test("the menu and contents buttons have a clear border and a hover state", async ({
  page,
}) => {
  await open(page, 390);
  const menu = page.getByRole("button", { name: "Open navigation" });
  expect(await style(menu, "border-top-color")).toBe(CONTROL_BORDER);
  await menu.hover();
  await expect(menu).not.toHaveCSS("background-color", "rgba(0, 0, 0, 0)");

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  const contents = page.getByRole("button", { name: "Contents list" });
  expect(await style(contents, "border-top-color")).toBe(CONTROL_BORDER);
  const before = await style(contents, "background-color");
  await contents.hover();
  await expect(contents).not.toHaveCSS("background-color", before);
});

for (const width of [320, 390]) {
  test(`the drawer's close button is clear of the text at ${width}px`, async ({
    page,
  }) => {
    await open(page, width);
    await page.getByRole("button", { name: "Open navigation" }).click();
    const drawer = page.getByRole("dialog", { name: "Navigation menu" });
    const close = drawer.getByRole("button", { name: "Close navigation" });
    const button = (await close.boundingBox())!;
    const text = drawer.getByText("Metadata-only collaboration insights");
    const words = (await text.boundingBox())!;
    // The focus ring reaches 4 px beyond the button.
    expect(words.x + words.width).toBeLessThanOrEqual(button.x - 4);
    expect(
      await text.evaluate(
        (element) => element.scrollWidth - element.clientWidth,
      ),
    ).toBeLessThanOrEqual(0);
    await close.hover();
    await expect(close).not.toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  });
}

test("a collapsed tooltip stays under the pointer and describes only what is new", async ({
  page,
}) => {
  await open(page, 1440);
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  const sidebar = page.locator("aside");
  await expect(sidebar).toHaveCSS("width", "58px");
  await page.mouse.move(700, 400);
  const tooltip = page.getByRole("tooltip");

  const link = sidebar.getByRole("link", { name: "Findings" });
  await link.hover();
  await expect(tooltip).toHaveText("Findings");
  await expect(link).not.toHaveAttribute("aria-describedby");
  const box = (await tooltip.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, {
    steps: 12,
  });
  await expect(tooltip).toHaveText("Findings");
  await page.keyboard.press("Escape");
  await expect(tooltip).toHaveCount(0);

  const toggle = sidebar.getByRole("button", { name: "Expand sidebar" });
  // The click left focus on the toggle: move it away first.
  await link.focus();
  await toggle.focus();
  await expect(toggle).toHaveAccessibleDescription("Ctrl+B");
  await sidebar
    .getByRole("navigation")
    .evaluate((element) => element.dispatchEvent(new Event("scroll")));
  await expect(tooltip).toHaveCount(0);
});

test("the account panel writes the role with a capital", async ({ page }) => {
  await open(page, 1440);
  await page.getByRole("button", { name: /^Signed in as/ }).click();
  await expect(
    page.locator("aside").getByText("owner", { exact: true }),
  ).toHaveText("Owner", { useInnerText: true });
});

test("the contents list marks the last section at the end of the page", async ({
  page,
}) => {
  await open(page, 1440, "/");
  const contents = page.getByRole("navigation", { name: "Contents" });
  const last = contents.getByRole("link").last();
  await expect(last).toBeVisible();
  await page.evaluate(() =>
    window.scrollTo(0, document.documentElement.scrollHeight),
  );
  await expect(last).toHaveAttribute("aria-current", "location");
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(contents.getByRole("link").first()).toHaveAttribute(
    "aria-current",
    "location",
  );
});
