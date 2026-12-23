import path from "node:path";

// Resolve aliases and relative paths before checking layer ownership.
const layers = new Set(["app", "features", "domain", "shared"]);
const testPath =
  /(^|[/\\])(tests?|__tests__|mocks|fixtures)([/\\.]|$)|\.(test|spec)\./;
const hasLayer = (parts) => layers.has(parts[0]);
const isOwned = (parts) => parts.length > 1 && hasLayer(parts);
const boundaries = {
  meta: {
    type: "problem",
    schema: [],
    messages: {
      boundary:
        "Forbidden module dependency '{{source}}'. Allowed flow: app -> features/domain/shared; features -> domain/shared (no cross-feature private imports); shared -> shared only; domain -> domain only (no external/runtime packages). See ADR-015.",
      ownership:
        "Production module '{{source}}' has no architectural owner. Place files inside src/app, src/features/<feature>, src/domain, or src/shared. See ADR-015.",
      testSource:
        "Test or fixture source '{{source}}' is not allowed in production src/. Move tests, mocks, and fixtures under frontend/tests/. See ADR-015.",
      computed:
        "Module specifiers must be static string literals so dependency boundaries can be verified. Replace dynamic expressions with a literal import path.",
    },
  },
  create(context) {
    const root = path.resolve(context.cwd, "src");
    const owner = path.relative(root, context.filename).split(path.sep);
    function check(node, source) {
      if (typeof source !== "string") {
        context.report({ node, messageId: "computed" });
        return;
      }
      const target = source.startsWith("@/")
        ? path.resolve(root, source.slice(2))
        : source.startsWith(".")
          ? path.resolve(path.dirname(context.filename), source)
          : null;
      const parts = target ? path.relative(root, target).split(path.sep) : [];
      const forbidden =
        path.isAbsolute(source) ||
        source.startsWith("file:") ||
        (target && parts[0] === "..") ||
        testPath.test(source) ||
        (target &&
          (!hasLayer(parts) || testPath.test(path.relative(root, target)))) ||
        (owner[0] === "shared" &&
          ["app", "features", "domain"].includes(parts[0])) ||
        (owner[0] === "domain" &&
          (["app", "features", "shared"].includes(parts[0]) || !target)) ||
        (owner[0] === "features" &&
          (parts[0] === "app" ||
            (parts[0] === "features" && owner[1] !== parts[1])));
      if (forbidden)
        context.report({ node, messageId: "boundary", data: { source } });
    }
    return {
      Program: (node) => {
        const source = path.relative(root, context.filename);
        if (testPath.test(source))
          context.report({ node, messageId: "testSource", data: { source } });
        else if (!isOwned(owner))
          context.report({ node, messageId: "ownership", data: { source } });
      },
      ImportDeclaration: (node) => check(node, node.source.value),
      ExportNamedDeclaration: (node) => {
        if (node.source) check(node, node.source.value);
      },
      ExportAllDeclaration: (node) => check(node, node.source.value),
      TSImportType: (node) => check(node, node.source?.value),
      ImportExpression: (node) => check(node, node.source.value),
      CallExpression: (node) => {
        if (node.callee.name === "require")
          check(node, node.arguments[0]?.value);
      },
    };
  },
};
export default boundaries;
