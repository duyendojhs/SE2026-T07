import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import ts from "typescript";
import { expect, it } from "vitest";
import { verifyGraph } from "../tooling/verify-graph";

function options(root: string): ts.CompilerOptions {
  const config = ts.readConfigFile("tsconfig.json", ts.sys.readFile);
  return {
    ...ts.parseJsonConfigFileContent(config.config, ts.sys, process.cwd())
      .options,
    paths: { "@/*": [`${root}/*`] },
  };
}

it("keeps the production graph inside src, fixture-free and acyclic", () => {
  const root = path.resolve("src");
  expect(() => verifyGraph(root, options(root))).not.toThrow();
  expect(fs.existsSync("app")).toBe(false);
});

it.each([
  ['export * from "./b";', "export const value = 1;", null],
  ['import("@/b");', "export const value = 1;", null],
  ['require("./b");', "export const value = 1;", null],
  ['import "./b";', 'export * from "@/a";', "Cycle:"],
  ['import("@/b");', 'require("./a");', "Cycle:"],
  ["import(name);", "export const value = 1;", "Computed dependency:"],
  ["require(name);", "export const value = 1;", "Computed dependency:"],
  ['import "../outside";', "export const value = 1;", "Outside source:"],
  ['import "@/fixtures/data";', "export const value = 1;", "Test dependency:"],
])("validates isolated graph: %s / %s", (a, b, error) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "foundation-graph-"));
  const root = path.join(temporary, "src");
  try {
    fs.mkdirSync(root);
    fs.writeFileSync(path.join(root, "a.ts"), a);
    fs.writeFileSync(path.join(root, "b.ts"), b);
    fs.writeFileSync(
      path.join(temporary, "outside.ts"),
      "export const value = 1;",
    );
    if (a.includes("fixtures")) {
      fs.mkdirSync(path.join(root, "fixtures"));
      fs.writeFileSync(
        path.join(root, "fixtures/data.ts"),
        "export const value = 1;",
      );
    }
    const verify = () => verifyGraph(root, options(root));
    if (error) expect(verify).toThrow(error);
    else expect(verify).not.toThrow();
  } finally {
    // Only this test's mkdtemp directory is owned and removed by the test.
    fs.rmSync(temporary, { recursive: true });
  }
});
