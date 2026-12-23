// The TypeScript equivalent of Python's `ast` indexing: every named function-like and class,
// and every place where something is called. The rules are in docs/truth-typescript.md.
//
// Usage: node list_symbols.js <path to the typescript package> <repo root> <output.json>
// Lines are 1-based. Columns are 0-based UTF-16 units, as the language server counts them.
const fs = require("fs");
const path = require("path");

const [typescriptDir, root, outFile] = process.argv.slice(2);
const ts = require(path.resolve(typescriptDir));

const SKIP_DIRS = new Set([".git", "node_modules", "dist", "build", "coverage"]);
const SOURCE = /\.(ts|tsx|mts|cts)$/;

function walk(dir, found, configs) {
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (!SKIP_DIRS.has(entry.name)) walk(full, found, configs);
    } else if (entry.isFile()) {
      if (SOURCE.test(entry.name)) found.push(full);
      if (/^tsconfig.*\.json$/.test(entry.name)) configs.push(relative(full));
    }
  }
}

function relative(full) {
  return path.relative(root, full).split(path.sep).join("/");
}

// `(x as T)!` and the like: the expression inside is what counts.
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

// `(() => { class X {} return X })()`: the class that such a call hands back, or null.
function returnedClass(node) {
  if (!node || !ts.isCallExpression(node)) return null;
  const called = unwrap(node.expression);
  if (!isFunctionValue(called) || !called.body || !ts.isBlock(called.body)) return null;
  const returns = called.body.statements.find(ts.isReturnStatement);
  const name = returns && returns.expression && unwrap(returns.expression);
  if (!name || !ts.isIdentifier(name)) return null;
  return called.body.statements.find(
    (s) => ts.isClassDeclaration(s) && s.name && s.name.text === name.text) || null;
}

const isFunctionValue = (node) => node && (ts.isArrowFunction(node) || ts.isFunctionExpression(node));
const isClassLike = (node) => ts.isClassDeclaration(node) || ts.isClassExpression(node);
// The body of an interface, or of `type X = { ... }`: what it declares, a call can point at.
const isShape = (node) =>
  ts.isInterfaceDeclaration(node) || (ts.isTypeLiteralNode(node) && ts.isTypeAliasDeclaration(node.parent));

// `run(): void` and `run: () => void` declare the same method.
function isDeclaredMethod(node) {
  if (!node.parent || !isShape(node.parent)) return false;
  if (ts.isMethodSignature(node)) return true;
  let type = ts.isPropertySignature(node) ? node.type : undefined;
  while (type && ts.isParenthesizedTypeNode(type)) type = type.type;
  return Boolean(type) && ts.isFunctionTypeNode(type);
}

function indexFile(file, getterNames) {
  const rel = relative(file);
  const text = fs.readFileSync(file, "utf8").replace(/^﻿/, "");
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
  const moduleId = `${rel}::<module>`;
  const result = { symbols: [], sites: [], aliases: [], error: source.parseDiagnostics.length > 0 };

  const at = (position) => {
    const { line, character } = source.getLineAndCharacterOfPosition(position);
    return { line: line + 1, col: character };
  };

  // `declaration` is the whole statement, `name` the node a "go to definition" lands on.
  function addSymbol(qualname, kind, declaration, name, extra = {}) {
    const symbol = {
      id: `${rel}::${qualname}`,
      kind,
      ...at(name.getStart(source)),
      start: at(declaration.getStart(source)).line,
      end: at(declaration.getEnd()).line,
      ...extra,
    };
    result.symbols.push(symbol);
    return symbol.id;
  }

  function addSite(expression, kind, caller) {
    const target = unwrap(expression);
    if (!target) return;
    if (target.kind === ts.SyntaxKind.SuperKeyword) {
      result.sites.push({ ...at(target.getStart(source)), caller, kind: "super" });
      return;
    }
    let name = null;
    if (ts.isIdentifier(target)) name = target;
    else if (ts.isPropertyAccessExpression(target)) name = target.name;
    if (name) result.sites.push({ ...at(name.getStart(source)), caller, kind });
  }

  function memberName(node) {
    return node.name.getText(source);
  }

  // prefix: the qualified name new declarations hang under. caller: the node a call belongs to.
  function visit(node, prefix, caller) {
    // Decorators run in the surrounding scope, not inside the thing they decorate.
    if (ts.canHaveDecorators(node)) {
      for (const decorator of ts.getDecorators(node) || []) {
        const expression = decorator.expression;
        if (ts.isCallExpression(expression)) {
          addSite(expression.expression, "decorator", caller);
          expression.arguments.forEach((a) => visit(a, prefix, caller));
        } else {
          addSite(expression, "decorator", caller);
        }
      }
    }

    if (ts.isDecorator(node)) return;

    if (ts.isClassDeclaration(node) && node.name) {
      addSymbol(prefix + node.name.text, "class", node, node.name);
      children(node, `${prefix}${node.name.text}.`, caller); // a class body is not a caller
      return;
    }
    if (ts.isInterfaceDeclaration(node) || (ts.isTypeAliasDeclaration(node) && ts.isTypeLiteralNode(node.type))) {
      children(node, `${prefix}${node.name.text}.`, caller);
      return;
    }
    if (isDeclaredMethod(node)) {
      addSymbol(prefix + memberName(node), "method", node, node.name);
      return;
    }
    if (ts.isFunctionDeclaration(node) && node.name) {
      const id = addSymbol(prefix + node.name.text, "function", node, node.name);
      children(node, `${prefix}${node.name.text}.`, id);
      return;
    }
    const inClass = node.parent && isClassLike(node.parent);
    if (inClass && (ts.isMethodDeclaration(node) || ts.isAccessor(node))) {
      const name = memberName(node);
      const extra = ts.isAccessor(node) ? { accessor: true } : {};
      const id = addSymbol(prefix + name, "method", node, node.name, extra);
      children(node, `${prefix}${name}.`, id);
      return;
    }
    if (inClass && ts.isConstructorDeclaration(node)) {
      const keyword = node.getChildren(source).find((c) => c.kind === ts.SyntaxKind.ConstructorKeyword);
      const id = addSymbol(`${prefix}constructor`, "method", node, keyword || node, { constructs: true });
      children(node, `${prefix}constructor.`, id);
      return;
    }
    if (
      (ts.isVariableDeclaration(node) || ts.isPropertyDeclaration(node)) &&
      node.name && (ts.isIdentifier(node.name) || ts.isPrivateIdentifier(node.name))
    ) {
      const value = unwrap(node.initializer);
      const name = node.name.text;
      if (isFunctionValue(value)) {
        const kind = ts.isPropertyDeclaration(node) ? "method" : "function";
        const id = addSymbol(prefix + name, kind, node, node.name);
        children(value, `${prefix}${name}.`, id);
        return;
      }
      if (value && ts.isClassExpression(value)) {
        addSymbol(prefix + name, "class", node, node.name);
        children(value, `${prefix}${name}.`, caller);
        return;
      }
      // `const s = attrs`: calling `s` calls `attrs`, so remember where the right side is.
      // A class handed back by an immediately called function is followed the same way.
      const built = returnedClass(value);
      if (built || (value && (ts.isIdentifier(value) || ts.isPropertyAccessExpression(value)))) {
        const to = built ? built.name : ts.isIdentifier(value) ? value : value.name;
        const target = at(to.getStart(source));
        result.aliases.push({ ...at(node.name.getStart(source)), to_line: target.line, to_col: target.col });
      }
    }

    if (ts.isCallExpression(node)) {
      if (node.expression.kind !== ts.SyntaxKind.ImportKeyword) addSite(node.expression, "call", caller);
    } else if (ts.isNewExpression(node)) {
      addSite(node.expression, "ctor", caller);
    } else if (ts.isTaggedTemplateExpression(node)) {
      addSite(node.tag, "call", caller);
    } else if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = node.tagName;
      if (!(ts.isIdentifier(tag) && /^[a-z]/.test(tag.text))) addSite(tag, "jsx", caller);
    } else if (ts.isPropertyAccessExpression(node) && getterNames.has(node.name.text)) {
      const parent = node.parent;
      const isCallee = (ts.isCallExpression(parent) || ts.isNewExpression(parent)) && parent.expression === node;
      if (!isCallee) addSite(node, "property", caller);
    }

    children(node, prefix, caller);
  }

  function children(node, prefix, caller) {
    ts.forEachChild(node, (child) => visit(child, prefix, caller));
  }

  children(source, "", moduleId);
  return { rel, result, source };
}

function getterNamesOf(files) {
  const names = new Set();
  for (const file of files) {
    const source = ts.createSourceFile(file, fs.readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true);
    const visit = (node) => {
      if (ts.isAccessor(node) && ts.isIdentifier(node.name)) names.add(node.name.text);
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  return names;
}

const found = [];
const configs = [];
walk(path.resolve(root), found, configs);
const getterNames = getterNamesOf(found);
const files = {};
for (const file of found) {
  const { rel, result } = indexFile(file, getterNames);
  files[rel] = result;
}
fs.writeFileSync(outFile, JSON.stringify({ typescript: ts.version, tsconfigs: configs, files }));
