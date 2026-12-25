import { expect, test } from "@playwright/test";
import { API_ORIGIN } from "./fixtures/api";
import { CORS, installPagesFixture } from "./fixtures/pages";

// Defects fixed before that unit tests cannot see: they are about layout,
// scrolling and real keyboard input.

test.use({ viewport: { width: 390, height: 844 } });

test("Pulse: a failed submit is in view and keeps the answers", async ({
  page,
}) => {
  const fixture = await installPagesFixture(page);
  await page.route(
    `${API_ORIGIN}/api/v1/tenants/acme/pulse/responses`,
    (route) => route.fulfill({ status: 500, headers: CORS, json: {} }),
  );
  await page.goto("/pulse");
  const answers = page.getByRole("radio", { name: /4 — High/ });
  await expect(answers).toHaveCount(3);
  for (const answer of await answers.all()) await answer.check();

  await page.getByRole("button", { name: "Submit weekly pulse" }).click();

  const message = page.getByRole("main").getByRole("alert");
  await expect(message).toContainText("Could not submit your pulse response");
  await expect(message).toBeFocused();
  await expect(message).toBeInViewport({ ratio: 1 });
  for (const answer of await answers.all()) await expect(answer).toBeChecked();
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("Coaching: a five-digit year keeps the page and the input", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const fixture = await installPagesFixture(page);
  await page.goto("/coaching");
  // The open agreement for the selected metric is what reads the date.
  await expect(page.getByTestId("active-agreements")).toBeVisible();
  await page.getByRole("button", { name: "New agreement" }).click();
  const date = page.getByLabel("Active from");

  // Month, day, then a year with one digit too many, typed key by key.
  await date.focus();
  await page.keyboard.type("1231");
  await page.keyboard.type("20260");

  await expect(date).toHaveValue("20260-12-31");
  await expect(
    page.getByRole("button", { name: "Create agreement" }),
  ).toBeVisible();
  expect(errors).toEqual([]);
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("Collaboration graph: selecting a node shows its details in view", async ({
  page,
}) => {
  const fixture = await installPagesFixture(page);
  await page.goto("/collaboration-graph");
  await page.getByRole("button", { name: "Show network graph" }).click();

  await page.getByRole("button", { name: /^Member an-fixture,/ }).click();

  // Its first lines, so that sub-pixel rounding of the panel edge cannot fail it.
  const details = page.getByRole("region", { name: "Selection details" });
  await expect(details.getByText("Member: an-fixture")).toBeInViewport({
    ratio: 1,
  });
  await expect(details.getByRole("listitem").first()).toBeInViewport({
    ratio: 1,
  });
  expect(fixture.unexpectedRequests).toEqual([]);
});

test("Contribution map: names stay visible when scrolled right", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 640 });
  const fixture = await installPagesFixture(page);
  await page.goto("/contribution-map");
  const region = page.getByRole("region", { name: "Contribution map" });
  const name = region.getByRole("rowheader", { name: "an-fixture" });
  await expect(name).toBeVisible();

  const scrolled = await region.evaluate((element) => {
    element.scrollLeft = element.scrollWidth;
    return element.scrollLeft;
  });
  expect(scrolled).toBeGreaterThan(0);

  const frame = (await region.boundingBox())!;
  const cell = (await name.boundingBox())!;
  expect(Math.abs(cell.x - frame.x)).toBeLessThan(2);
  await name.scrollIntoViewIfNeeded();
  await expect(name).toBeInViewport({ ratio: 1 });
  expect(fixture.unexpectedRequests).toEqual([]);
});
