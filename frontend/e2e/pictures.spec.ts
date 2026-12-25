import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext } from "@playwright/test";
import { installPagesFixture } from "./fixtures/pages";

const SITE = "https://ghcoach.duyendo.id.vn";

/** The server's HTML, as a link preview reads it: no script runs. */
async function head(request: APIRequestContext, path: string) {
  const html = await (await request.get(path)).text();
  const find = (pattern: string) =>
    new RegExp(pattern).exec(html)?.[1]?.replaceAll("&amp;", "&");
  return {
    meta: (name: string) =>
      find(`<meta (?:property|name)="${name}" content="([^"]*)"`),
    link: (rel: string) => find(`<link rel="${rel}" href="([^"]*)"`),
  };
}

test("the standalone server serves the icons and the share picture", async ({
  request,
}) => {
  const page = await head(request, "/login");
  expect(page.meta("og:title")).toBeTruthy();
  expect(page.meta("og:description")).toBeTruthy();
  expect(page.meta("og:image:alt")).toBeTruthy();
  expect(page.meta("twitter:card")).toBe("summary_large_image");
  expect(page.meta("og:image:width")).toBe("1200");
  expect(page.meta("og:image:height")).toBe("630");

  const pictures = [page.meta("og:image"), page.meta("twitter:image")];
  for (const address of pictures) {
    // Absolute and public, never the address the server listens on.
    expect(address).toMatch(new RegExp(`^${SITE}/opengraph-image`));
  }
  const files = [
    [page.link("icon"), "image/svg+xml"],
    [page.link("apple-touch-icon"), "image/png"],
    [pictures[0]!.slice(SITE.length), "image/png"],
  ] as const;
  for (const [path, type] of files) {
    const answer = await request.get(path!);
    expect(answer.status(), path).toBe(200);
    expect(answer.headers()["content-type"]).toBe(type);
    expect((await answer.body()).length).toBeLessThan(200_000);
  }
});

const PAGES = [
  ["/login", "branch-drawing"],
  ["/install", "connect-drawing"],
  ["/no-such-page", "lost-drawing"],
] as const;

for (const [path, drawing] of PAGES) {
  for (const width of [1440, 390, 320]) {
    test(`${path} fits ${width}px with its drawing`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await installPagesFixture(page);
      await page.goto(path);
      const picture = page.getByTestId(drawing);
      await expect(picture).toBeVisible();
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth - window.innerWidth,
        ),
      ).toBeLessThanOrEqual(0);
      if (path === "/login" && width < 1024) {
        expect((await picture.boundingBox())!.width).toBeLessThanOrEqual(300);
      }
      if (width === 320) return;
      const results = await new AxeBuilder({ page }).analyze();
      expect(
        results.violations
          .filter((v) => v.impact === "serious" || v.impact === "critical")
          .map((v) => v.id),
      ).toEqual([]);
    });
  }
}
