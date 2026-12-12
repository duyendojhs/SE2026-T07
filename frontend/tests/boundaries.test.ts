import { ESLint } from "eslint";
import { beforeAll, describe, expect, it } from "vitest";

const eslint = new ESLint();
// Load Next's full ESLint configuration outside each assertion's time budget.
beforeAll(async () => {
  await eslint.calculateConfigForFile("src/app/layout.tsx");
}, 30000);
describe("module boundaries", () => {
  it.each([
    ["shared/check.ts", "@/features/example/model"],
    ["shared/check.ts", "../features/example/model"],
    ["shared/check.ts", "@/domain/model"],
    ["shared/check.ts", "../app/layout"],
    ["domain/check.ts", "react"],
    ["domain/check.ts", "../shared/components/ui/Panel"],
    ["features/a/check.ts", "@/app/layout"],
    ["features/a/check.ts", "../../app/layout"],
    ["features/a/check.ts", "../b/private"],
    ["shared/check.ts", "../../tests/setup"],
    ["shared/check.ts", "@/shared/example.test.ts"],
  ])("rejects %s importing %s", async (file, dependency) => {
    const [result] = await eslint.lintText(`import '${dependency}';`, {
      filePath: `src/${file}`,
    });
    expect(
      result.messages.some(
        (message) => message.ruleId === "foundation/boundaries",
      ),
    ).toBe(true);
  });
  it("allows downward alias and relative imports", async () => {
    const [result] = await eslint.lintText(
      'import "@/shared/config/navigation"; import "../shared/config/navigation";',
      { filePath: "src/app/check.ts" },
    );
    expect(result.errorCount).toBe(0);
  });
});
