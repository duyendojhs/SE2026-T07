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

it.each(["app", "features", "domain", "shared"])(
  "accepts import-free production graph ownership: %s",
  (layer) => {
    const temporary = fs.mkdtempSync(
      path.join(os.tmpdir(), "foundation-ownership-"),
    );
    const root = path.join(temporary, "src");
    try {
      const directory = path.join(root, layer);
      fs.mkdirSync(directory, { recursive: true });
      fs.writeFileSync(
        path.join(directory, "model.ts"),
        "export const value = 1;",
      );
      expect(() => verifyGraph(root, options(root))).not.toThrow();
    } finally {
      fs.rmSync(temporary, { recursive: true });
    }
  },
);

it.each([
  ["unowned/model.ts", "Unknown owner:"],
  ["app.ts", "Unknown owner:"],
  ["app/fixtures/model.ts", "Test dependency:"],
  ["tests/model.ts", "Test dependency:"],
  ["shared/model.test.ts", "Test dependency:"],
])("rejects invalid import-free production source %s", (file, error) => {
  const temporary = fs.mkdtempSync(
    path.join(os.tmpdir(), "foundation-ownership-"),
  );
  const root = path.join(temporary, "src");
  try {
    const filename = path.join(root, file);
    fs.mkdirSync(path.dirname(filename), { recursive: true });
    fs.writeFileSync(filename, "export const value = 1;");
    expect(() => verifyGraph(root, options(root))).toThrow(error);
  } finally {
    fs.rmSync(temporary, { recursive: true });
  }
});

it.each(["@/unowned/model", "../unowned/model"])(
  "rejects resolved local target with unknown ownership: %s",
  (specifier) => {
    const temporary = fs.mkdtempSync(
      path.join(os.tmpdir(), "foundation-ownership-"),
    );
    const root = path.join(temporary, "src");
    try {
      const source = path.join(root, "app/check.ts");
      const target = path.join(root, "unowned/model.ts");
      fs.mkdirSync(path.dirname(source), { recursive: true });
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(
        source,
        `export type Model = import("${specifier}").Model;`,
      );
      fs.writeFileSync(target, "export interface Model { value: number }");
      const resolved = ts.resolveModuleName(
        specifier,
        source,
        options(root),
        ts.sys,
      ).resolvedModule?.resolvedFileName;
      expect(resolved && fs.realpathSync(resolved)).toBe(
        fs.realpathSync(target),
      );
      expect(() => verifyGraph(root, options(root))).toThrow("Unknown owner:");
    } finally {
      fs.rmSync(temporary, { recursive: true });
    }
  },
);

it("keeps test-to-production imports outside the production graph", () => {
  const temporary = fs.mkdtempSync(
    path.join(os.tmpdir(), "foundation-ownership-"),
  );
  const root = path.join(temporary, "src");
  try {
    const production = path.join(root, "domain/model.ts");
    const test = path.join(temporary, "tests/model.test.ts");
    fs.mkdirSync(path.dirname(production), { recursive: true });
    fs.mkdirSync(path.dirname(test), { recursive: true });
    fs.writeFileSync(production, "export interface Model { value: number }");
    fs.writeFileSync(test, 'import type { Model } from "../src/domain/model";');
    const resolved = ts.resolveModuleName(
      "../src/domain/model",
      test,
      options(root),
      ts.sys,
    ).resolvedModule?.resolvedFileName;
    expect(resolved && fs.realpathSync(resolved)).toBe(
      fs.realpathSync(production),
    );
    expect(() => verifyGraph(root, options(root))).not.toThrow();
  } finally {
    fs.rmSync(temporary, { recursive: true });
  }
});

it.each([
  ['export * from "./b";', "export const value = 1;", null],
  ['import("@/app/b");', "export const value = 1;", null],
  ['require("./b");', "export const value = 1;", null],
  ['import "./b";', 'export * from "@/app/a";', "Cycle:"],
  ['import("@/app/b");', 'require("./a");', "Cycle:"],
  ["import(name);", "export const value = 1;", "Computed dependency:"],
  ["require(name);", "export const value = 1;", "Computed dependency:"],
  ['import "../../outside";', "export const value = 1;", "Outside source:"],
  [
    'import "@/app/fixtures/data";',
    "export const value = 1;",
    "Test dependency:",
  ],
])("validates isolated graph: %s / %s", (a, b, error) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "foundation-graph-"));
  const root = path.join(temporary, "src");
  try {
    fs.mkdirSync(path.join(root, "app"), { recursive: true });
    fs.writeFileSync(path.join(root, "app/a.ts"), a);
    fs.writeFileSync(path.join(root, "app/b.ts"), b);
    fs.writeFileSync(
      path.join(temporary, "outside.ts"),
      "export const value = 1;",
    );
    if (a.includes("fixtures")) {
      fs.mkdirSync(path.join(root, "app/fixtures"));
      fs.writeFileSync(
        path.join(root, "app/fixtures/data.ts"),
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

it.each([
  [
    'export interface A { peer?: import("./b").B }',
    "export interface B { value: number }",
    "./b",
    null,
  ],
  [
    'export interface A { peer?: import("@/app/b").B }',
    'export interface B { peer?: import("./a").A }',
    "@/app/b",
    "Cycle:",
  ],
  [
    'export interface A { peer?: import("./b").B }',
    'export interface B { peer?: import("./a").A }',
    "./b",
    "Cycle:",
  ],
  [
    'export interface A { peer?: typeof import("./b") }',
    'export interface B { peer?: typeof import("./a") }',
    "./b",
    "Cycle:",
  ],
  [
    'export interface A { peer?: import("../../outside").B }',
    "export interface B { value: number }",
    "../../outside",
    "Outside source:",
  ],
  [
    'export interface A { peer?: import("../../tests/fixture").B }',
    "export interface B { value: number }",
    "../../tests/fixture",
    "Outside source:",
  ],
  [
    'import type { B } from "./b"; export interface A { peer?: B }',
    'import type { A } from "./a"; export interface B { peer?: A }',
    "./b",
    "Cycle:",
  ],
])("validates resolved type dependency: %s", (a, b, specifier, error) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "foundation-type-"));
  const root = path.join(temporary, "src");
  const aPath = path.join(root, "app/a.ts");
  try {
    fs.mkdirSync(path.join(root, "app"), { recursive: true });
    fs.writeFileSync(aPath, a);
    fs.writeFileSync(path.join(root, "app/b.ts"), b);
    fs.writeFileSync(
      path.join(temporary, "outside.ts"),
      "export interface B { value: number }",
    );
    fs.mkdirSync(path.join(temporary, "tests"));
    fs.writeFileSync(
      path.join(temporary, "tests", "fixture.ts"),
      "export interface B { value: number }",
    );
    expect(
      ts.transpileModule(a, { reportDiagnostics: true }).diagnostics,
    ).toEqual([]);
    expect(
      ts.resolveModuleName(specifier, aPath, options(root), ts.sys)
        .resolvedModule?.resolvedFileName,
    ).toBeTruthy();
    const verify = () => verifyGraph(root, options(root));
    if (error) expect(verify).toThrow(error);
    else expect(verify).not.toThrow();
  } finally {
    const resolved = fs.realpathSync(temporary);
    expect(path.dirname(resolved)).toBe(fs.realpathSync(os.tmpdir()));
    expect(path.basename(resolved).startsWith("foundation-type-")).toBe(true);
    fs.rmSync(resolved, { recursive: true });
  }
});
