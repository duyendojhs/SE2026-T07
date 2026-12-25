import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN } from "./fixtures/api";
import { CORS, installPagesFixture } from "./fixtures/pages";

const TENANT = `${API_ORIGIN}/api/v1/tenants/acme`;

async function openGraph(page: Page, logins: string[], width: number) {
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
        nodes: members,
        edges: members.map((member, index) => ({
          source: member.id,
          target: members[(index + 1) % members.length].id,
          kind: "review",
          count: index + 1,
        })),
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

