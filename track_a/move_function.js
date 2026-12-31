// For mutate_lines.py: how to move a top-level function to a new file and re-export it.
//
// Usage: node move_function.js <path to the typescript package> <repo root> <ids.json> <output.json>
// ids.json: ["src/a.ts::f", ...]. The output has, per id, {reason} if it cannot be moved safely, or
// {file, content, start, end, text}: the new file, and what replaces the function in the old one.
const fs = require("fs");
const path = require("path");

const [typescriptDir, root, idsFile, outFile] = process.argv.slice(2);
const ts = require(path.resolve(typescriptDir));
const SKIP_DIRS = new Set([".git", "node_modules", "dist", "build", "coverage"]);

function walk(dir, found) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory() && !SKIP_DIRS.has(entry.name)) walk(full, found);
    else if (entry.isFile() && /\.(ts|tsx|mts|cts)$/.test(entry.name)) found.push(full);
  }
  return found;
}

const files = walk(path.resolve(root), []);
const program = ts.createProgram(files, {
  noEmit: true, skipLibCheck: true, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ESNext,
  module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler,
  allowImportingTsExtensions: true, types: [],
});
const checker = program.getTypeChecker();

function has(statement, keyword) {
  return (ts.canHaveModifiers(statement) && ts.getModifiers(statement) || []).some((m) => m.kind === keyword);
}

// Whether this repo writes `./a.ts`, `./a.js` or `./a` in its imports: the most used form.
function importStyle() {
  const seen = { ts: 0, js: 0, none: 0 };
  for (const file of files) {
    for (const node of program.getSourceFile(file).statements) {
      const from = (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier;
      if (from && from.text.startsWith(".")) seen[/\.tsx?$/.test(from.text) ? "ts" : /\.jsx?$/.test(from.text) ? "js" : "none"]++;
    }
  }
  return Object.keys(seen).reduce((best, key) => (seen[key] > seen[best] ? key : best));
}
const style = importStyle();

function specifier(file) {
  const { name, ext } = path.parse(file);
  return `./${name}${{ ts: ext, js: ext.replace("t", "j"), none: "" }[style]}`;
}

// Every declaration an identifier can stand for: `{ f }` in an object names a property and a value.
function declarationsOf(node) {
  let symbol = checker.getSymbolAtLocation(node);
  if (ts.isShorthandPropertyAssignment(node.parent)) symbol = checker.getShorthandAssignmentValueSymbol(node.parent);
  if (ts.isExportSpecifier(node.parent)) symbol = checker.getExportSpecifierLocalTargetSymbol(node.parent);
  return (symbol && symbol.declarations) || [];
}

function eachIdentifier(node, visit) {
  if (ts.isIdentifier(node)) visit(node);
  ts.forEachChild(node, (child) => eachIdentifier(child, visit));
}

function statementOf(source, name) {
  return source.statements.filter((s) =>
    (ts.isFunctionDeclaration(s) && s.name && s.name.text === name) ||
    (ts.isVariableStatement(s) && s.declarationList.declarations.some((d) => d.name.getText(source) === name)));
}

// The import statement `node`, with only the names in `used`.
function trimmed(node, used, source) {
  const clause = node.importClause;
  const parts = [];
  if (clause.name && used.has(clause)) parts.push(clause.name.text);
  const bindings = clause.namedBindings;
  if (bindings && ts.isNamespaceImport(bindings) && used.has(bindings)) parts.push(bindings.getText(source));
  if (bindings && ts.isNamedImports(bindings)) {
    const names = bindings.elements.filter((e) => used.has(e)).map((e) => e.getText(source));
    if (names.length) parts.push(`{ ${names.join(", ")} }`);
  }
  if (!parts.length) return null;
  return `import ${clause.isTypeOnly ? "type " : ""}${parts.join(", ")} from ${node.moduleSpecifier.getText(source)}`;
}

function plan(id) {
  const [rel, name] = id.split("::");
  const file = path.join(path.resolve(root), rel);
  const source = program.getSourceFile(file);
  if (!source) return { reason: "its file is not read" };
  if (/@jsx/.test(source.text)) return { reason: "its file sets its own JSX" };
  const found = statementOf(source, name);
  if (!found.length) return { reason: "not a top-level function" };
  const statement = found[0];
  if (found.length > 1 || (ts.isVariableStatement(statement) && statement.declarationList.declarations.length > 1)) {
    return { reason: "it shares its statement, or has overloads" };
  }
  if (has(statement, ts.SyntaxKind.DefaultKeyword)) return { reason: "the default export" };
  const inside = (d) => d.pos >= statement.pos && d.end <= statement.end;

  const imported = new Set(); // import specifiers it uses
  const own = new Map(); // exported names of its module it uses -> is it only a type
  const hidden = new Set(); // other names of its module
  eachIdentifier(statement, (node) => {
    for (const d of declarationsOf(node)) {
      if (d.getSourceFile() !== source || inside(d)) continue;
      if (ts.isImportSpecifier(d) || ts.isImportClause(d) || ts.isNamespaceImport(d)) {
        imported.add(d);
        continue;
      }
      let top = d;
      while (top.parent && top.parent !== source) top = top.parent;
      if (top !== d && !ts.isVariableDeclaration(d)) continue; // a member: reached through its owner
      if (has(top, ts.SyntaxKind.ExportKeyword) && !has(top, ts.SyntaxKind.DefaultKeyword)) {
        own.set(node.text, ts.isInterfaceDeclaration(d) || ts.isTypeAliasDeclaration(d));
      } else hidden.add(node.text);
    }
  });
  if (hidden.size) return { reason: `uses private names of its module: ${[...hidden].slice(0, 3).join(", ")}` };

  let usedInModule = false;
  for (const other of source.statements) {
    if (other !== statement) eachIdentifier(other, (n) => { if (declarationsOf(n).some(inside)) usedInModule = true; });
  }
  const { dir, ext } = path.parse(file);
  const newFile = path.join(dir, `_moved_${name}${ext}`);
  if (fs.existsSync(newFile)) return { reason: "the new file exists" };

  const lines = source.statements.filter((s) => ts.isImportDeclaration(s) && s.importClause)
    .map((s) => trimmed(s, imported, source)).filter(Boolean);
  if (own.size) {
    const names = [...own].sort().map(([n, type]) => (type ? `type ${n}` : n));
    lines.push(`import { ${names.join(", ")} } from '${specifier(file)}'`);
  }
  const start = statement.getStart(source, true); // with its doc comment
  let body = source.text.slice(start, statement.end);
  const exported = has(statement, ts.SyntaxKind.ExportKeyword);
  if (!exported) {
    const at = statement.getStart(source) - start;
    body = `${body.slice(0, at)}export ${body.slice(at)}`;
  }
  const from = `from '${specifier(newFile)}'`;
  const text = !exported ? `import { ${name} } ${from}`
    : usedInModule ? `import { ${name} } ${from}\nexport { ${name} }` : `export { ${name} } ${from}`;
  const position = (offset) => {
    const { line, character } = source.getLineAndCharacterOfPosition(offset);
    return [line, character];
  };
  return {
    file: path.relative(path.resolve(root), newFile).split(path.sep).join("/"),
    content: `${lines.join("\n")}${lines.length ? "\n\n" : ""}${body}\n`,
    start: position(start), end: position(statement.end), text,
  };
}

const ids = JSON.parse(fs.readFileSync(idsFile, "utf8"));
fs.writeFileSync(outFile, JSON.stringify(Object.fromEntries(ids.map((id) => [id, plan(id)]))));
