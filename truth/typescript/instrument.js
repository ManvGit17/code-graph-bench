// Adds one statement to the start of every named function in a COPY of a repo:
//     globalThis.__cgb?.(<number>)
// It stays on the same line, so line numbers do not move. hook.mjs defines __cgb.
//
// Which functions, and their ids, come from list_symbols.js: a function is matched to its symbol
// by the position of its name. A function with no symbol gets no hook: its calls count as made by
// the named function around it, as in the static key.
//
// Usage: node instrument.js <path to the typescript package> <root of the copy> <listing.json> <output.json>
// The output keeps, for every file, what is needed to read a stack position later: the inserted
// text, where each named function starts and ends, and where classes and super(...) calls are.
// Lines are 1-based, columns 0-based, both as in the file before the change.
const fs = require("fs");
const path = require("path");

const [typescriptDir, root, listingFile, outFile] = process.argv.slice(2);
const ts = require(path.resolve(typescriptDir));
const listing = JSON.parse(fs.readFileSync(listingFile, "utf8"));
const hooks = []; // the number in the code is the place in this list
const files = {};

const isFunctionValue = (node) => node && (ts.isArrowFunction(node) || ts.isFunctionExpression(node));

// `(x as T)!` and the like: the expression inside is what counts, as in list_symbols.js.
function unwrap(node) {
  while (
    node &&
    (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isNonNullExpression(node) ||
      ts.isSatisfiesExpression(node) || ts.isTypeAssertionExpression(node) ||
      ts.isExpressionWithTypeArguments(node))
  ) {
    node = node.expression;
  }
  return node;
}

function change(rel, info) {
  const file = path.join(root, rel);
  const text = fs.readFileSync(file, "utf8").replace(/^\uFEFF/, "");
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
  const symbols = new Map(info.symbols.map((s) => [`${s.line}:${s.col}`, s]));
  const inserts = []; // [position, text]
  const result = { scopes: [], classes: [], supers: [], inserts: [] };

  const at = (position) => {
    const { line, character } = source.getLineAndCharacterOfPosition(position);
    return [line + 1, character];
  };
  const symbolAt = (name) => {
    const [line, col] = at(name.getStart(source));
    return symbols.get(`${line}:${col}`);
  };
  const newHook = (id, kind, generator = false) => {
    hooks.push({ id, kind, generator });
    // An object being made: the frame above may be a constructor nobody wrote, so ask for one more.
    const more = kind === "class" || kind === "constructor" ? ", 3" : "";
    return `globalThis.__cgb?.(${hooks.length - 1}${more})`;
  };

  // `node` is the function itself, `symbol` the name it has in the key.
  function addFunction(node, symbol, kind) {
    if (!symbol || !node.body) return; // no body: an overload, an abstract or a declared method
    result.scopes.push({ id: symbol.id, start: at(node.getStart(source)), end: at(node.getEnd()) });
    const hook = newHook(symbol.id, kind, Boolean(node.asteriskToken));
    if (!ts.isBlock(node.body)) { // `(x) => x + 1` becomes `(x) => (hook, x + 1)`
      inserts.push([node.body.getStart(source), `(${hook}, `], [node.body.getEnd(), ")"]);
      return;
    }
    let position = node.body.getStart(source) + 1;
    for (const statement of node.body.statements) { // "use strict" has to stay first
      if (!ts.isExpressionStatement(statement) || !ts.isStringLiteral(statement.expression)) break;
      position = statement.getEnd();
    }
    inserts.push([position, `;${hook};`]);
  }

  function addClass(node, symbol) {
    if (node.flags & ts.NodeFlags.Ambient) return; // `declare class`
    if (node.members.some((m) => ts.isConstructorDeclaration(m) && m.body)) return;
    // No written constructor: a private field runs whenever an object is made.
    const brace = node.members.pos;
    result.classes.push({ start: at(node.getStart(source)), end: at(brace) });
    if (symbol) inserts.push([brace, ` #__cgb = ${newHook(symbol.id, "class")};`]);
  }

  function visit(node) {
    if (ts.isFunctionDeclaration(node) && node.name) {
      addFunction(node, symbolAt(node.name), "function");
    } else if (ts.isMethodDeclaration(node)) {
      addFunction(node, symbolAt(node.name), "function");
    } else if (ts.isAccessor(node)) {
      addFunction(node, symbolAt(node.name), "accessor");
    } else if (ts.isConstructorDeclaration(node)) {
      const keyword = node.getChildren(source).find((c) => c.kind === ts.SyntaxKind.ConstructorKeyword);
      addFunction(node, symbolAt(keyword || node), "constructor");
    } else if (ts.isClassDeclaration(node)) {
      addClass(node, node.name && symbolAt(node.name));
    } else if (ts.isClassExpression(node)) {
      addClass(node, named.get(node));
    } else if (ts.isVariableDeclaration(node) || ts.isPropertyDeclaration(node)) {
      const value = unwrap(node.initializer);
      if (isFunctionValue(value)) addFunction(value, symbolAt(node.name), "function");
      if (value && ts.isClassExpression(value)) named.set(value, symbolAt(node.name));
    } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.SuperKeyword) {
      result.supers.push(at(node.getStart(source)));
    }
    ts.forEachChild(node, visit);
  }
  const named = new Map(); // class expression -> the symbol of the variable it is assigned to
  visit(source);

  // At one position the order they were found in is kept. `)` closes an inner arrow first, and
  // inner arrows are found later, so closing brackets at one place are interchangeable anyway.
  const ordered = inserts.map((x, i) => [...x, i]).sort((a, b) => a[0] - b[0] || a[2] - b[2]);
  let changed = "", from = 0;
  for (const [position, added] of ordered) {
    changed += text.slice(from, position) + added;
    from = position;
    result.inserts.push([...at(position), added.length]);
  }
  fs.writeFileSync(file, changed + text.slice(from));
  return result;
}

for (const [rel, info] of Object.entries(listing.files)) files[rel] = change(rel, info);
fs.writeFileSync(outFile, JSON.stringify({ hooks, files }));
