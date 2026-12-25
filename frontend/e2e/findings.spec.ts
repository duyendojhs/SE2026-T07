import { expect, test, type Page } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN, installApiFixture } from "./fixtures/api";

const finding = (id: string, title: string, status: string) => ({
  id,
  rule_id: "stale_pr",
  rule_version: 1,
  severity: "warning",
  confidence: "medium",
  priority_score: 1,
  status,
  title,
  description: "Synthetic finding.",
  scope: "team",
  action: "Agree who picks it up.",
  falsification: null,
  evidence: {},
  metrics: {},
  evidence_links: [],
  dedupe_key: id,
  detected_at: "2026-12-21T02:15:42.531904+00:00",
  resolved_at: null,
});
const FINDINGS = [
  finding("f-open", "Open synthetic finding", "open"),
  finding("f-done", "Resolved synthetic finding", "resolved"),
];

async function mockFindings(page: Page) {
  const fixture = await installApiFixture(page);
  const headers = {
    "access-control-allow-credentials": "true",
    "access-control-allow-origin": APP_ORIGIN,
  };
  await page.route(`${API_ORIGIN}/api/v1/tenants/acme/findings**`, (route) => {
    const url = new URL(route.request().url());
    const id = url.pathname.split("/findings/")[1];
    const status = url.searchParams.get("status");
    return route.fulfill({
      headers,
      json: id
        ? FINDINGS.find((item) => item.id === id)
        : FINDINGS.filter((item) => !status || item.status === status),
    });
  });
  return fixture;
}

test.use({ viewport: { width: 390, height: 844 } });

test("Back and Back to findings return to the filtered list", async ({
  page,
}) => {
  const fixture = await mockFindings(page);
  await page.goto("/findings");
  const status = page.getByLabel("Status");
  const open = page.getByRole("link", {
    name: "Open synthetic finding",
    exact: true,
  });
  const resolved = page.getByRole("link", {
    name: "Resolved synthetic finding",
    exact: true,
  });
  await expect(resolved).toBeVisible();
  await status.focus();
  await status.selectOption("open");
  await expect(resolved).toBeHidden();
  await expect(status).toBeFocused();

  const filteredList = async () => {
    await expect(page).toHaveURL(/\/findings\?status=open$/);
    await expect(status).toHaveValue("open");
    await expect(open).toBeVisible();
    await expect(resolved).toBeHidden();
  };
  await open.click();
  // Level 2 is the detail page: the list's cards carry the title at level 3.
  await expect(
    page.getByRole("heading", { level: 2, name: "Open synthetic finding" }),
  ).toBeVisible();
  await page.goBack();
  await filteredList();

  await open.click();
  await page.getByRole("link", { name: "Back to findings" }).click();
  await filteredList();

  await page.reload();
  await filteredList();
  expect(fixture.unexpectedRequests).toEqual([]);
});
