// Named things the key folds into the function around them: named function expressions
// (`return function handler() {}`) and functions written as members of an object literal
// (`{ then() {}, handler: (m) => {} }`). Scoring only: a tool that names one of these is
// understood as naming the code that holds it. The key itself does not use this.
//
// Usage: node list_folded.js <path to the typescript package> <repo root> <output.json>
// Writes {file: [{name, qual, line}]}, line 1-based, qual the names from the outermost object.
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

const isFunctionValue = (n) => n && (ts.isArrowFunction(n) || ts.isFunctionExpression(n));

// `proxy` for the object in `const proxy = { ... }`, `rules.proxy` for one inside another.
function ownerNames(object) {
  const names = [];
  for (let node = object; node; node = node.parent) {
    if (ts.isPropertyAssignment(node) && node.name) names.unshift(node.name.getText());
    else if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name)) {
      names.unshift(node.name.text);
      break;
    }
  }
  return names;
}

const result = {};
for (const file of walk(path.resolve(root), []).sort()) {
  const source = ts.createSourceFile(file, fs.readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true);
  const rel = path.relative(root, file).split(path.sep).join("/");
  const found = [];
  const add = (nameNode, qual) => {
    const { line } = source.getLineAndCharacterOfPosition(nameNode.getStart(source));
    found.push({ name: nameNode.getText(source), qual, line: line + 1 });
  };
  const visit = (node) => {
    if (ts.isFunctionExpression(node) && node.name) add(node.name, node.name.text);
    if (node.parent && ts.isObjectLiteralExpression(node.parent) && node.name && !ts.isComputedPropertyName(node.name)) {
      const member = ts.isMethodDeclaration(node) || ts.isAccessor(node) ||
        (ts.isPropertyAssignment(node) && isFunctionValue(node.initializer));
      if (member) add(node.name, [...ownerNames(node.parent), node.name.getText(source)].join("."));
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  if (found.length) result[rel] = found;
}
fs.writeFileSync(outFile, JSON.stringify(result));
