import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import ts from "typescript";
import { ESLint } from "eslint";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { verifyGraph } from "../tooling/verify-graph";

const eslint = new ESLint();
const fixtureRoot = fs.mkdtempSync(
  path.join(os.tmpdir(), "foundation-domain-"),
);
for (const layer of ["domain", "app", "shared"]) {
  const directory = path.join(fixtureRoot, "src", layer);
  fs.mkdirSync(directory, { recursive: true });
  fs.writeFileSync(path.join(directory, "check.ts"), "export {};\n");
}
fs.writeFileSync(
  path.join(fixtureRoot, "src/domain/model.ts"),
  "export interface Model { value: number }\n",
);
fs.writeFileSync(
  path.join(fixtureRoot, "src/shared/index.ts"),
  "export const value = 1;\n",
);
fs.mkdirSync(path.join(fixtureRoot, "tests"));
fs.writeFileSync(
  path.join(fixtureRoot, "tests/consumer.ts"),
  'import type { Model } from "../src/domain/model";\nexport type TestModel = Model;\n',
);
const domainEslint = new ESLint({
  cwd: fixtureRoot,
  overrideConfigFile: path.resolve("eslint.config.mjs"),
});
// Load Next's full ESLint configuration outside each assertion's time budget.
beforeAll(async () => {
  await eslint.calculateConfigForFile("src/app/layout.tsx");
  await domainEslint.calculateConfigForFile(
    path.join(fixtureRoot, "src/domain/check.ts"),
  );
}, 30000);
afterAll(() => {
  const resolved = fs.realpathSync(fixtureRoot);
  expect(path.dirname(resolved)).toBe(fs.realpathSync(os.tmpdir()));
  expect(path.basename(resolved).startsWith("foundation-domain-")).toBe(true);
  fs.rmSync(resolved, { recursive: true });
});
describe("module boundaries", () => {
  it.each(["app", "features", "domain", "shared"])(
    "accepts an import-free production module owned by %s",
    async (layer) => {
      const [result] = await eslint.lintText("export const value = 1;", {
        filePath: `src/${layer}/check.ts`,
      });
      expect(result.messages.some((message) => message.fatal)).toBe(false);
      expect(
        result.messages.filter(
          (message) => message.ruleId === "foundation/boundaries",
        ),
      ).toEqual([]);
    },
  );
  it.each(["src/unowned/check.ts", "src/app.ts"])(
    "rejects import-free production source without layer ownership: %s",
    async (file) => {
      const [result] = await eslint.lintText("export const value = 1;", {
        filePath: file,
      });
      expect(result.messages.some((message) => message.fatal)).toBe(false);
      expect(
        result.messages
          .filter((message) => message.ruleId === "foundation/boundaries")
          .map((message) => message.messageId),
      ).toEqual(["ownership"]);
    },
  );
  it.each([
    "src/app/fixtures/data.ts",
    "src/tests/check.ts",
    "src/shared/model.test.ts",
  ])(
    "rejects test or fixture source inside production src: %s",
    async (file) => {
      const [result] = await eslint.lintText("export const value = 1;", {
        filePath: file,
      });
      expect(result.messages.some((message) => message.fatal)).toBe(false);
      expect(
        result.messages
          .filter((message) => message.ruleId === "foundation/boundaries")
          .map((message) => message.messageId),
      ).toEqual(["testSource"]);
    },
  );
  it.each(["@/unowned/model", "../unowned/model", "@/application"])(
    "rejects a local target without layer ownership: %s",
    async (specifier) => {
      const [result] = await eslint.lintText(`import "${specifier}";`, {
        filePath: "src/app/check.ts",
      });
      expect(result.messages.some((message) => message.fatal)).toBe(false);
      expect(
        result.messages
          .filter((message) => message.ruleId === "foundation/boundaries")
          .map((message) => message.messageId),
      ).toEqual(["boundary"]);
    },
  );
  it.each(["@/shared", "../shared"])(
    "accepts resolved directory-index dependency: %s",
    async (specifier) => {
      const root = path.join(fixtureRoot, "src");
      const source = path.join(root, "app/check.ts");
      const index = path.join(root, "shared/index.ts");
      const code = `import { value } from "${specifier}"; export { value };`;
      fs.writeFileSync(source, code);
      const config = ts.readConfigFile("tsconfig.json", ts.sys.readFile);
      const options = {
        ...ts.parseJsonConfigFileContent(config.config, ts.sys, process.cwd())
          .options,
        paths: { "@/*": [`${root}/*`] },
      };
      const resolved = ts.resolveModuleName(specifier, source, options, ts.sys)
        .resolvedModule?.resolvedFileName;
      expect(resolved && fs.realpathSync(resolved)).toBe(
        fs.realpathSync(index),
      );
      expect(() => verifyGraph(root, options)).not.toThrow();
      const [result] = await domainEslint.lintText(code, { filePath: source });
      expect(result.messages.some((message) => message.fatal)).toBe(false);
      expect(
        result.messages
          .filter((message) => message.ruleId === "foundation/boundaries")
          .map((message) => message.messageId),
      ).toEqual([]);
    },
  );
  it("allows test source to depend on production source", async () => {
    const [result] = await domainEslint.lintText(
      'import "../src/domain/model";',
      {
        filePath: path.join(fixtureRoot, "tests/consumer.ts"),
      },
    );
    expect(result.messages.some((message) => message.fatal)).toBe(false);
    expect(
      result.messages.filter(
        (message) => message.ruleId === "foundation/boundaries",
      ),
    ).toEqual([]);
  });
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
  // Synthetic package names test lexical policy; these snippets do not resolve modules.
  it.each([
    ["installed UI package", 'import { Activity } from "lucide-react";'],
    ["unapproved bare package", 'import type { Value } from "pure-logic";'],
    ["scoped package", 'import type { Value } from "@scope/pure-logic";'],
    ["package subpath", 'import type { Value } from "pure-logic/core";'],
    ["Node runtime", 'import fs from "node:fs";'],
    ["React control", 'import type { ReactNode } from "react";'],
    ["Next.js control", 'import { redirect } from "next/navigation";'],
    ["named re-export", 'export { Activity } from "lucide-react";'],
    ["star re-export", 'export * from "lucide-react";'],
    ["literal dynamic import", 'import("lucide-react");'],
    ["direct require", 'require("lucide-react");'],
    [
      "type-import expression",
      'type Icon = import("lucide-react").LucideIcon;',
    ],
    ["module type query", 'type Icons = typeof import("lucide-react");'],
  ])("rejects domain external dependency: %s", async (_kind, code) => {
    const [result] = await domainEslint.lintText(code, {
      filePath: path.join(fixtureRoot, "src/domain/check.ts"),
    });
    expect(result.messages.some((message) => message.fatal)).toBe(false);
    expect(
      result.messages
        .filter((message) => message.ruleId === "foundation/boundaries")
        .map((message) => message.messageId),
    ).toEqual(["boundary"]);
  });
  it.each([
    [
      "relative domain",
      "src/domain/check.ts",
      'import type { Model } from "./model";',
    ],
    [
      "alias domain",
      "src/domain/check.ts",
      'import type { Model } from "@/domain/model";',
    ],
    [
      "app package",
      "src/app/check.ts",
      'import { Activity } from "lucide-react";',
    ],
    [
      "shared package",
      "src/shared/check.ts",
      'import { Activity } from "lucide-react";',
    ],
  ])("permits valid dependency: %s", async (_kind, file, code) => {
    const [result] = await domainEslint.lintText(code, {
      filePath: path.join(fixtureRoot, file),
    });
    expect(result.messages.some((message) => message.fatal)).toBe(false);
    expect(
      result.messages.filter(
        (message) => message.ruleId === "foundation/boundaries",
      ),
    ).toEqual([]);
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
