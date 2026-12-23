// Which class members implement or override a declared member, by the type checker.
// Scoring only: an answer that names an implementation of an expected method is neither right
// nor wrong (docs/truth-typescript.md). The key itself does not use this.
//
// Usage: node list_overrides.js <path to the typescript package> <repo root> <output.json>
// Writes [{declared, implementation}], each the position of a name (1-based line, 0-based column).
const fs = require("fs");
const path = require("path");

const [typescriptDir, root, outFile] = process.argv.slice(2);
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

const files = walk(path.resolve(root), []).sort();
const program = ts.createProgram(files, {
  target: ts.ScriptTarget.Latest, module: ts.ModuleKind.ESNext,
  moduleResolution: ts.ModuleResolutionKind.Bundler, allowImportingTsExtensions: true,
  jsx: ts.JsxEmit.Preserve, noEmit: true, skipLibCheck: true, types: [],
});
const checker = program.getTypeChecker();
const inRepo = new Set(files.map((f) => f.split(path.sep).join("/").toLowerCase()));

// The position of a declaration's name, or null outside the repo.
function position(declaration) {
  const source = declaration.getSourceFile();
  if (!inRepo.has(source.fileName.toLowerCase())) return null;
  const name = declaration.name || declaration;
  const { line, character } = source.getLineAndCharacterOfPosition(name.getStart(source));
  const rel = path.relative(root, source.fileName).split(path.sep).join("/");
  return { file: rel, line: line + 1, col: character };
}

// Every class and interface above this one.
function ancestors(node, seen = new Set()) {
  for (const clause of node.heritageClauses || []) {
    for (const written of clause.types) {
      const type = checker.getTypeAtLocation(written);
      const symbol = type.aliasSymbol || type.symbol;
      for (const declaration of (symbol && symbol.declarations) || []) {
        if (seen.has(declaration)) continue;
        seen.add(declaration);
        ancestors(declaration, seen);
      }
    }
  }
  return seen;
}

// The member itself, and for `match = otherFunction` the function it is set to.
function implementations(member) {
  const found = [member];
  let value = member.initializer;
  if (value && (ts.isIdentifier(value) || ts.isPropertyAccessExpression(value))) {
    let symbol = checker.getSymbolAtLocation(ts.isIdentifier(value) ? value : value.name);
    if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    found.push(...((symbol && symbol.declarations) || []));
  }
  return found;
}

const pairs = [];
function visit(node) {
  if ((ts.isClassDeclaration(node) || ts.isClassExpression(node)) && node.heritageClauses) {
    const above = [...ancestors(node)];
    for (const member of node.members) {
      if (!member.name || !ts.isIdentifier(member.name)) continue;
      for (const ancestor of above) {
        const type = checker.getTypeAtLocation(ancestor.name || ancestor);
        const property = type && checker.getPropertyOfType(type, member.name.text);
        for (const declaration of (property && property.declarations) || []) {
          const declared = position(declaration);
          if (!declared || declaration === member) continue;
          for (const one of implementations(member)) {
            const implementation = position(one);
            if (implementation) pairs.push({ declared, implementation });
          }
        }
      }
    }
  }
  ts.forEachChild(node, visit);
}

for (const source of program.getSourceFiles()) {
  if (inRepo.has(source.fileName.toLowerCase())) visit(source);
}
fs.writeFileSync(outFile, JSON.stringify(pairs));
