import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { installPagesFixture } from "./fixtures/pages";
import { loadRoute, ROUTES } from "./fixtures/routes";

const VIEWPORTS = [
  { name: "mobile", width: 390, height: 844 },
  { name: "desktop", width: 1366, height: 768 },
] as const;

for (const route of ROUTES) {
  for (const viewport of VIEWPORTS) {
    test(`axe ${route.name} at ${viewport.width}x${viewport.height}`, async ({
      page,
    }, testInfo) => {
      await page.setViewportSize({
        width: viewport.width,
        height: viewport.height,
      });
      const fixture = await installPagesFixture(page);
      await loadRoute(page, route);

      const results = await new AxeBuilder({ page }).analyze();
      const violations = results.violations.flatMap((violation) =>
        violation.nodes.map((node) => ({
          route: route.path,
          viewport: `${viewport.width}x${viewport.height}`,
          rule: violation.id,
          impact: violation.impact,
          target: node.target,
          summary: node.failureSummary,
        })),
      );
      const report = JSON.stringify(
        {
          route: route.path,
          viewport: `${viewport.width}x${viewport.height}`,
          violations,
        },
        null,
        2,
      );
      console.info(
        violations.length === 0
          ? `axe ${route.path} ${viewport.width}x${viewport.height}: no violations`
          : `axe violations:\n${report}`,
      );
      await testInfo.attach("axe-violations.json", {
        body: report,
        contentType: "application/json",
      });

      const blocking = violations.filter(
        ({ impact }) => impact === "serious" || impact === "critical",
      );
      expect(
        blocking,
        blocking
          .map(
            ({ route: path, viewport: size, rule, target }) =>
              `${path} ${size}: ${rule} at ${target.join(", ")}`,
          )
          .join("\n"),
      ).toEqual([]);
      expect(fixture.unexpectedRequests).toEqual([]);
    });
  }
}
