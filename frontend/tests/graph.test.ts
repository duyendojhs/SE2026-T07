import fs from "node:fs";
import path from "node:path";
import ts from "typescript";
import { expect, it } from "vitest";

it("keeps the production graph inside src, fixture-free and acyclic", () => {
  const root = path.resolve("src");
  const config = ts.readConfigFile("tsconfig.json", ts.sys.readFile);
  const { options } = ts.parseJsonConfigFileContent(
    config.config,
    ts.sys,
    process.cwd(),
  );
  const files = ts.sys.readDirectory(root, [".ts", ".tsx"]);
  const visiting = new Set<string>();
  const visited = new Set<string>();
  function visit(file: string): void {
    const canonical = path.resolve(file);
    expect(visiting.has(canonical), `Cycle at ${canonical}`).toBe(false);
    if (visited.has(canonical)) return;
    visiting.add(canonical);
    const source = ts.createSourceFile(
      file,
      fs.readFileSync(file, "utf8"),
      ts.ScriptTarget.Latest,
      true,
    );
    function walk(node: ts.Node): void {
      if (
        (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) &&
        node.moduleSpecifier &&
        ts.isStringLiteral(node.moduleSpecifier)
      ) {
        const name = node.moduleSpecifier.text;
        if (name.startsWith(".") || name.startsWith("@/")) {
          const target = ts.resolveModuleName(name, file, options, ts.sys)
            .resolvedModule?.resolvedFileName;
          // CSS is resolved by Next.js, not TypeScript's module resolver.
          if (!name.endsWith(".css"))
            expect(target, `${file}: ${name}`).toBeDefined();
          if (target) {
            expect(path.relative(root, target).startsWith("..")).toBe(false);
            expect(target).not.toMatch(/(?:fixtures|mocks|__tests__|\.test\.)/);
            visit(target);
          }
        }
      }
      ts.forEachChild(node, walk);
    }
    walk(source);
    visiting.delete(canonical);
    visited.add(canonical);
  }
  files.forEach(visit);
  expect(fs.existsSync("app")).toBe(false);
  expect(visited.size).toBeGreaterThan(0);
});
