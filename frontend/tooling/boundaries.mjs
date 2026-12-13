import path from "node:path";

// Resolve aliases and relative paths before checking layer ownership.
const boundaries = {
  meta: {
    type: "problem",
    schema: [],
    messages: {
      boundary: "Forbidden module dependency: {{source}}",
      computed:
        "Module specifiers must be string literals for dependency verification.",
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
        /(^|[/\\])(tests?|__tests__|mocks|fixtures)([/\\.]|$)/.test(source) ||
        /\.(test|spec)\./.test(source) ||
        (owner[0] === "shared" &&
          ["app", "features", "domain"].includes(parts[0])) ||
        (owner[0] === "domain" &&
          (["app", "features", "shared"].includes(parts[0]) ||
            /^(react|react-dom|next)(\/|$)/.test(source))) ||
        (owner[0] === "features" &&
          (parts[0] === "app" ||
            (parts[0] === "features" && owner[1] !== parts[1])));
      if (forbidden)
        context.report({ node, messageId: "boundary", data: { source } });
    }
    return {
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
