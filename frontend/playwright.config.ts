import { defineConfig, devices } from "@playwright/test";
import { API_ORIGIN, APP_ORIGIN } from "./e2e/fixtures/api";

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.spec.ts",
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  workers: 2,
  // Ends a hung run early enough to still write the report.
  globalTimeout: 5 * 60_000,
  // The HTML report would otherwise contain the commit author's name and email.
  captureGitInfo: { commit: false, diff: false },
  timeout: 30_000,
  expect: { timeout: 5_000 },
  outputDir: "test-results",
  reporter: [
    ["list"],
    ["html", { outputFolder: "playwright-report", open: "never" }],
    ["json", { outputFile: "test-results/results.json" }],
    ["./e2e/ui-reporter.ts"],
  ],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: APP_ORIGIN,
    serviceWorkers: "block",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: {
    command: "node e2e/serve-standalone.mjs",
    url: APP_ORIGIN,
    env: { API_ORIGIN },
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
