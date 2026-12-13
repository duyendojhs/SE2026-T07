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
      'import "@/shared/components/ui/Panel"; import "../shared/components/ui/Panel";',
      { filePath: "src/app/not-found.tsx" },
    );
    expect(result.errorCount).toBe(0);
  });
  it.each([
    [
      "src/shared/check.ts",
      'type View = typeof import("@/app/layout").default;',
    ],
    [
      "src/shared/check.ts",
      'type View = typeof import("../app/layout").default;',
    ],
    ["src/domain/check.ts", 'type Node = import("react").ReactNode;'],
    ["src/shared/check.ts", 'type Test = typeof import("../../tests/setup");'],
    [
      "src/shared/check.ts",
      'type External = typeof import("/external/project/model");',
    ],
  ])("rejects forbidden type dependency in %s: %s", async (file, code) => {
    const [result] = await eslint.lintText(code, { filePath: file });
    expect(result.messages.some((message) => message.fatal)).toBe(false);
    expect(
      result.messages
        .filter((message) => message.ruleId === "foundation/boundaries")
        .map((message) => message.messageId),
    ).toEqual(["boundary"]);
  });
  it.each([
    'type View = typeof import("@/shared/components/ui/Panel").Panel;',
    'type View = typeof import("../shared/components/ui/Panel").Panel;',
  ])("allows downward type dependency: %s", async (code) => {
    const [result] = await eslint.lintText(code, {
      filePath: "src/app/check.ts",
    });
    expect(result.messages.some((message) => message.fatal)).toBe(false);
    expect(
      result.messages.filter(
        (message) => message.ruleId === "foundation/boundaries",
      ),
    ).toEqual([]);
  });
  it("preserves conventional type-only import enforcement", async () => {
    const [result] = await eslint.lintText(
      'import type RootLayout from "@/app/layout";',
      { filePath: "src/shared/check.ts" },
    );
    expect(result.messages.some((message) => message.fatal)).toBe(false);
    expect(
      result.messages
        .filter((message) => message.ruleId === "foundation/boundaries")
        .map((message) => message.messageId),
    ).toEqual(["boundary"]);
  });
  it.each([
    'export { value } from "@/features/example/model";',
    'export * from "../features/example/model";',
    'import("@/features/example/model");',
    'import("../features/example/model");',
    'require("@/features/example/model");',
    'require("../features/example/model");',
    'import "../../../backend/app/model";',
    'import "@/../tests/setup";',
    'import "/external/project/model";',
    'import "file:///external/project/model";',
  ])("rejects non-static and external dependency: %s", async (code) => {
    const [result] = await eslint.lintText(code, {
      filePath: "src/shared/check.ts",
    });
    expect(
      result.messages.some(
        (message) =>
          message.ruleId === "foundation/boundaries" &&
          message.messageId === "boundary",
      ),
    ).toBe(true);
  });
  it.each(["import(name);", "require(name);", "import(`./${name}`);"])(
    "rejects computed specifier: %s",
    async (code) => {
      const [result] = await eslint.lintText(code, {
        filePath: "src/app/check.ts",
      });
      expect(
        result.messages.some((message) => message.messageId === "computed"),
      ).toBe(true);
    },
  );
  it.each([
    'export * from "@/shared/components/ui/Panel";',
    'import("../shared/components/ui/Panel");',
    'require("@/shared/components/ui/Panel");',
    "export const value = 1;",
  ])("permits valid module form: %s", async (code) => {
    const [result] = await eslint.lintText(code, {
      filePath: "src/app/not-found.tsx",
    });
    expect(
      result.messages.filter(
        (message) => message.ruleId === "foundation/boundaries",
      ),
    ).toEqual([]);
  });
});
