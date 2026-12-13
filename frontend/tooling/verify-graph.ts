import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

// Used by production verification and isolated positive/negative graph controls.
export function verifyGraph(root: string, options: ts.CompilerOptions): void {
  const canonicalRoot = fs.realpathSync(root);
  const layers = new Set(["app", "features", "domain", "shared"]);
  const visiting = new Set<string>();
  const visited = new Set<string>();
  function visit(file: string): void {
    const canonical = fs.realpathSync(file);
    const relative = path.relative(canonicalRoot, canonical);
    if (
      relative === ".." ||
      relative.startsWith(`..${path.sep}`) ||
      path.isAbsolute(relative)
    )
      throw new Error(`Outside source: ${file}`);
    if (
      /(^|[/\\])(tests?|__tests__|mocks|fixtures)([/\\.]|$)|\.(test|spec)\./.test(
        relative,
      )
    )
      throw new Error(`Test dependency: ${file}`);
    const parts = relative.split(path.sep);
    if (parts.length < 2 || !layers.has(parts[0]))
      throw new Error(`Unknown owner: ${file}`);
    if (visiting.has(canonical)) throw new Error(`Cycle: ${file}`);
    if (visited.has(canonical)) return;
    visiting.add(canonical);
    const source = ts.createSourceFile(
      file,
      fs.readFileSync(file, "utf8"),
      ts.ScriptTarget.Latest,
      true,
    );
    function dependency(node: ts.Expression | undefined): void {
      if (!node || !ts.isStringLiteral(node))
        throw new Error(`Computed dependency: ${file}`);
      const name = node.text;
      if (path.isAbsolute(name) || name.startsWith("file:"))
        throw new Error(`Outside source: ${name}`);
      const local = name.startsWith(".") || name.startsWith("@/");
      if (local && name.endsWith(".css")) {
        const css = name.startsWith("@/")
          ? path.resolve(root, name.slice(2))
          : path.resolve(path.dirname(file), name);
        if (path.relative(root, fs.realpathSync(css)).startsWith(".."))
          throw new Error(`Outside source: ${css}`);
        return; // Stylesheets are leaves; CSS imports are outside the TS graph.
      }
      const target = ts.resolveModuleName(
        name,
        file,
        options,
        ts.sys,
      ).resolvedModule;
      if (!target) throw new Error(`Unresolved dependency: ${name}`);
      if (!target.isExternalLibraryImport) visit(target.resolvedFileName);
    }
    function walk(node: ts.Node): void {
      if (
        (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) &&
        node.moduleSpecifier
      )
        dependency(node.moduleSpecifier);
      if (ts.isImportTypeNode(node))
        dependency(
          ts.isLiteralTypeNode(node.argument)
            ? node.argument.literal
            : undefined,
        );
      if (
        ts.isCallExpression(node) &&
        (node.expression.kind === ts.SyntaxKind.ImportKeyword ||
          (ts.isIdentifier(node.expression) &&
            node.expression.text === "require"))
      )
        dependency(node.arguments[0]);
      ts.forEachChild(node, walk);
    }
    walk(source);
    visiting.delete(canonical);
    visited.add(canonical);
  }
  ts.sys.readDirectory(root, [".ts", ".tsx"]).forEach(visit);
}
