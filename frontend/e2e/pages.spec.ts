import { readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

// Read from the source tree so that a new page is covered without editing this.
const APP_DIR = join(__dirname, "..", "src", "app");
const ROUTES = readdirSync(APP_DIR, { recursive: true, encoding: "utf8" })
  .map((file) => file.split(/[\\/]/))
  .filter((parts) => parts.at(-1) === "page.tsx")
  .map((parts) => parts.slice(0, -1).filter((part) => !part.startsWith("(")))
  .map((parts) => `/${parts.join("/").replace(/\[[^/]+\]/g, "placeholder")}`);

test("every page responds without a server error", async ({ request }) => {
  expect(ROUTES.length).toBeGreaterThan(0);
  for (const route of ROUTES) {
    const response = await request.get(route);
    expect.soft(response.status(), `status of ${route}`).toBeLessThan(500);
  }
});
