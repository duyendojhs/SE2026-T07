import { appendFileSync } from "node:fs";
import type { Reporter, TestCase, TestResult } from "@playwright/test/reporter";

export default class UiReporter implements Reporter {
  private passed = 0;
  private skipped = 0;
  private readonly problems: string[] = [];

  onTestEnd(test: TestCase, result: TestResult): void {
    const title = test.titlePath().filter(Boolean).join(" › ");
    if (result.status === "passed") {
      this.passed += 1;
    } else if (result.status === "skipped") {
      this.skipped += 1;
      this.problems.push(`Skipped: ${title}`);
    } else {
      this.problems.push(`Failed: ${title}`);
    }
  }

  async onEnd(): Promise<{ status: "failed" } | undefined> {
    const failed = this.problems.length - this.skipped;
    const total = this.passed + this.problems.length;
    const counts = `${total} tests: ${this.passed} passed, ${failed} failed, ${this.skipped} skipped.`;
    if (process.env.GITHUB_STEP_SUMMARY) {
      const lines = ["## Frontend UI Verification", "", counts, ""];
      lines.push(...this.problems.map((problem) => `- ${problem}`));
      appendFileSync(process.env.GITHUB_STEP_SUMMARY, `${lines.join("\n")}\n`);
    }
    if (total > 0 && this.skipped === 0) return;
    console.error(
      total === 0
        ? "UI suite ran no tests."
        : `Skipped UI tests are forbidden.\n${this.problems.join("\n")}`,
    );
    return { status: "failed" };
  }
}
