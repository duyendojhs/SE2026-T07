import type { Reporter, TestCase, TestResult } from "@playwright/test/reporter";

export default class NoSkippedTestsReporter implements Reporter {
  private readonly skipped: string[] = [];
  private finished = 0;

  onTestEnd(test: TestCase, result: TestResult): void {
    this.finished += 1;
    if (result.status === "skipped") {
      this.skipped.push(test.titlePath().join(" › "));
    }
  }

  async onEnd(): Promise<{ status: "failed" } | undefined> {
    if (this.finished === 0) {
      console.error("Frontend UI suite completed without running any tests.");
      return { status: "failed" };
    }
    if (this.skipped.length > 0) {
      console.error(
        `Skipped frontend UI tests are forbidden:\n${this.skipped.join("\n")}`,
      );
      return { status: "failed" };
    }
  }
}
