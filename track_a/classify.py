"""Failure taxonomy (plan, section 7): why was a right answer missed, or a wrong one given?

Reads the stored answers, the keys and the corpus source (`ast` only; no tool is run) and
writes results/track_a/python/taxonomy.json and docs/results/track-a-python-taxonomy.md.
Callers and callees only: a miss in impact or tests follows from a missed call edge.

Each failure gets the first category that applies, in the order of RULES.
"""
import ast
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "adapters"), str(HERE.parent / "truth" / "python")]

import common  # noqa: E402
import score  # noqa: E402
import table  # noqa: E402
import truth  # noqa: E402

COMMON_NAME = 5  # a short name defined in this many places or more
SAMPLE, SEED = 30, 20261219
RULES = {
    "callback": "runtime key only: every call went through library or generated code",
    "decorator": "applying a decorator",
    "module-level": "the caller is module-level code",
    "dispatch": "in the runtime key, not the static one; the target overrides a base class method",
    "import-alias": "the call uses another name than the target's (`import x as y`)",
    "re-export": "the name is reached through a module that does not define it",
    "ctor": "calling a class",
    "self-member": "`self.m()` or `cls.m()`, defined on the caller's own class",
    "inherited": "a method call whose target is defined on a base class",
    "common-name": f"a method or unimported name defined in {COMMON_NAME} or more places",
    "typed-member": "`x.m()` where x's class is written or constructed nearby",
    "untyped-member": "`x.m()` where x's class is not evident",
    "direct": "a plain name call",
    "other: property": "the target is a property: reading it runs it, with no call in the source",
    "other: dunder": "a `__x__` method run by syntax (`in`, `==`, `with`), with no call by that name",
    "other": "no call by that name at the site and none of the above",
}


def dotted(node):
    """`a.b.c` as ["a", "b", "c"]; None if it does not start at a name."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return [node.id, *reversed(parts)]


def is_constructed(value):
    name = dotted(value.func) if isinstance(value, ast.Call) else None
    return bool(name) and name[-1].lstrip("_")[:1].isupper()


class Source:
    """What the rules need to know about one repository's source."""

    def __init__(self, root):
        self.modules = common.index_repo(root)
        self.trees, self.imports, self.files = {}, {}, {}
        self._calls, self._categories = {}, {}
        self.kinds, self.defined, self.bases = {}, Counter(), {}
        self.properties = set()
        for path, module in self.modules.items():
            names = path.removesuffix(".py").split("/")
            if names[-1] == "__init__":
                names = names[:-1]
            for start in range(len(names)):
                self.files.setdefault(".".join(names[start:]), path)
            try:
                self.trees[path] = ast.parse((Path(root) / path).read_bytes())
            except SyntaxError:
                continue
            for symbol in module.symbols:
                self.kinds[symbol["id"]] = symbol["kind"]
            for name in {s["id"].split("::")[1] for s in module.symbols}:
                self.defined[name.rsplit(".", 1)[-1]] += 1
        for path, tree in self.trees.items():
            self.imports[path] = self.imported(path, tree)
        for path, tree in self.trees.items():
            self.class_bases(path, tree, [])
        for path, module in self.modules.items():
            for name, node in module._functions:
                if any((dotted(d) or [""])[-1].endswith("property") for d in node.decorator_list):
                    self.properties.add(name)

    def imported(self, path, tree):
        """local name -> (module it is imported from, original name or None for a module)."""
        found = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    found[a.asname or a.name.split(".")[0]] = (a.name if a.asname else a.name.split(".")[0], None)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level:  # relative to the package of this file
                    package = path.split("/")[:-node.level]
                    module = ".".join([*package, *([module] if module else [])])
                for a in node.names:
                    if f"{module}.{a.name}" in self.files:
                        found[a.asname or a.name] = (f"{module}.{a.name}", None)
                    else:
                        found[a.asname or a.name] = (module, a.name)
        return found

    def class_bases(self, path, node, parents):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                names = [*parents, child.name]
                found = []
                for base in child.bases:
                    parts = dotted(base.value if isinstance(base, ast.Subscript) else base)
                    found += filter(None, [self.find_class(path, parts)]) if parts else []
                self.bases[f"{path}::{'.'.join(names)}"] = found
                self.class_bases(path, child, names)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.class_bases(path, child, [*parents, child.name])
            else:
                self.class_bases(path, child, parents)

    def find_class(self, path, parts):
        name = parts[-1]
        local = f"{path}::{name}"
        if len(parts) == 1 and self.kinds.get(local) == "class":
            return local
        module, original = self.imports[path].get(parts[0], (None, None))
        target = self.files.get(module) if module else None
        wanted = original if len(parts) == 1 and original else name
        if target and self.kinds.get(f"{target}::{wanted}") == "class":
            return f"{target}::{wanted}"
        found = [i for i, k in self.kinds.items() if k == "class" and i.split("::")[1] == wanted]
        return found[0] if len(found) == 1 else None

    def ancestors(self, cls):
        seen, todo = [], list(self.bases.get(cls, ()))
        while todo:
            found = todo.pop(0)
            if found not in seen:
                seen.append(found)
                todo += self.bases.get(found, ())
        return seen

    def owner(self, symbol):
        """The class a method is defined on, or None."""
        parent = symbol.rsplit(".", 1)[0]
        return parent if "." in symbol.split("::")[1] and self.kinds.get(parent) == "class" else None

    def overrides(self, symbol):
        cls, name = self.owner(symbol), symbol.rsplit(".", 1)[-1]
        return bool(cls) and any(f"{a}.{name}" in self.kinds for a in self.ancestors(cls))

    def calls(self, path):
        if path not in self._calls:
            tree = self.trees.get(path, ast.Module(body=[], type_ignores=[]))
            self._calls[path] = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
        return self._calls[path]

    def sites(self, caller, lines):
        """Every call expression of the caller's file that covers one of the lines."""
        for node in self.calls(caller.split("::")[0]):
            if any(node.lineno <= n <= node.end_lineno for n in lines):
                yield node

    def site(self, caller, target, lines):
        """The call that names the target: (parts of the called expression, call node)."""
        path = caller.split("::")[0]
        short = target.split("::")[1].rsplit(".", 1)[-1]
        found = []
        for node in self.sites(caller, lines):
            parts = dotted(node.func) or ([None, node.func.attr] if isinstance(node.func, ast.Attribute) else None)
            if not parts:
                continue
            original = self.imports.get(path, {}).get(parts[0], (None, None))[1]
            if parts[-1] == short or (len(parts) == 1 and original == short):
                found.append((parts, node))
        return min(found, key=lambda f: f[1].end_lineno - f[1].lineno) if found else (None, None)

    def constructs(self, caller, target, lines):
        """Is there a call of the class that `target` (its `__init__`) belongs to?"""
        cls = target.rsplit(".", 1)[0].split("::")[1].rsplit(".", 1)[-1]
        return any((dotted(n.func) or [""])[-1] == cls for n in self.sites(caller, lines))

    def typed(self, caller, receiver):
        """Is the class of `receiver` (parts) written or constructed where the reader sees it?"""
        path, qualified = caller.split("::")
        if self.find_class(path, receiver) or receiver[-1][:1].isupper():
            return True
        names = qualified.split(".")
        scopes, node = [], self.trees.get(path)
        for name in names:
            node = next((c for c in ast.walk(node) if isinstance(
                c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and c.name == name), None)
            if node is None:
                break
            scopes.append(node)
        wanted = ".".join(receiver)
        if receiver[0] == "self" and len(receiver) > 1:
            scopes = [s for s in scopes if isinstance(s, ast.ClassDef)]
        else:
            scopes = scopes[-1:]
        for scope in scopes:
            for node in ast.walk(scope):
                if isinstance(node, ast.arg) and node.annotation and node.arg == wanted:
                    return True
                if isinstance(node, ast.AnnAssign) and ".".join(dotted(node.target) or []) == wanted:
                    return True
                if isinstance(node, ast.Assign) and is_constructed(node.value) and any(
                        ".".join(dotted(t) or []) == wanted for t in node.targets):
                    return True
                if isinstance(node, ast.withitem) and is_constructed(node.context_expr) \
                        and node.optional_vars and ".".join(dotted(node.optional_vars) or []) == wanted:
                    return True
        return False

    def other(self, target):
        if target in self.properties:
            return "other: property"
        name = target.rsplit(".", 1)[-1]
        return "other: dunder" if name.startswith("__") and name.endswith("__") else "other"

    def category(self, caller, target, kinds, lines, static):
        key = (caller, target, tuple(kinds), tuple(lines), static)
        if key not in self._categories:
            self._categories[key] = self.first_rule(*key)
        return self._categories[key]

    def first_rule(self, caller, target, kinds, lines, static):
        """The first rule of RULES that applies. `static`: is the edge in the static key too?"""
        for kind, name in (("via_external", "callback"), ("decorator", "decorator"), ("module", "module-level")):
            if kind in kinds:
                return name
        path, qualified = caller.split("::")
        target_path, target_name = target.split("::")
        short = target_name.rsplit(".", 1)[-1]
        if not static and self.overrides(target):
            return "dispatch"
        if short == "__init__" and self.constructs(caller, target, lines):
            return "ctor"
        parts, node = self.site(caller, target, lines)
        if parts is None:
            if self.kinds.get(target) == "class":
                return "ctor"
            return self.other(target)
        first = parts[0]
        module, original = self.imports.get(path, {}).get(first, (None, None))
        if len(parts) == 1:
            if parts[0] != short:
                return "import-alias"
            if original and self.files.get(module) != target_path:
                return "re-export"
        elif first is not None and module is not None and original is None:  # through a module
            chain = [module, *parts[1:-1]]
            found = self.files.get(".".join(chain))
            if found:
                if found != target_path:
                    return "re-export"
                return "ctor" if self.kinds.get(target) == "class" else "direct"
        if self.kinds.get(target) == "class":
            return "ctor"
        cls = self.owner(target)
        own = self.owner(caller) if "." in qualified else None
        if len(parts) > 1 or isinstance(node.func, ast.Attribute):
            receiver = parts[:-1]
            via_super = isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call) \
                and dotted(node.func.value.func) == ["super"]
            if via_super:
                return "inherited"
            if receiver in (["self"], ["cls"]) and cls and own:
                return "self-member" if cls == own else "inherited"
            if self.defined[short] >= COMMON_NAME:
                return "common-name"
            if receiver and receiver[0] is not None and self.typed(caller, receiver):
                declared = self.find_class(path, receiver)
                return "inherited" if declared and cls in self.ancestors(declared) else "typed-member"
            return "untyped-member"
        if not original and target_path != path and self.defined[short] >= COMMON_NAME:
            return "common-name"
        return "direct"


def edge_index(repo, key):
    edges = {}
    for e in truth.read_jsonl(truth.DATA / repo / f"{key}.jsonl.gz"):
        edges[e["from"], e["to"]] = e
    return edges


def call_lines(source, caller, target):
    """For an answer that is in no key: the lines of the caller that call something by that name."""
    path = caller.split("::")[0]
    names = target.split("::")[1].split(".")
    short = names[-2] if names[-1] == "__init__" and len(names) > 1 else names[-1]  # C() runs C.__init__
    module = source.modules.get(path)
    if module is None:
        return []
    lines = []
    for node in source.calls(path):
            parts = dotted(node.func) or ([None, node.func.attr] if isinstance(node.func, ast.Attribute) else None)
            if parts and parts[-1] == short:
                owner = module.enclosing_function(node.lineno) or module.module_id
                if owner == caller:
                    lines.append(node.lineno)
    return lines


def failures(records, keys, edges, source):
    """(miss or wrong, key, category, caller, target, lines) for every failure in one cell."""
    for record in records:
        question, symbol = record["question"], record["symbol"]
        if question not in ("callers", "callees") or record["status"] != "ok":
            continue
        pair = (lambda n: (n, symbol)) if question == "callers" else (lambda n: (symbol, n))
        for key_name in table.keys_for(record["tool"]):
            key = keys[key_name]
            answer, expected = score.adjusted(record, key)
            every = set().union(*(key.answer(question, symbol, k) for k in truth.KINDS))
            for node in sorted(every - answer - set(record["answer"])):
                caller, target = pair(node)
                edge = edges[key_name][caller, target]
                category = source.category(caller, target, edge["kinds"], edge["lines"],
                                           (caller, target) in edges["static"])
                yield "miss", key_name, category, caller, target, edge["lines"], truth.kind_of(edge)
            for node in sorted(answer - expected):
                caller, target = pair(node)
                if target.endswith("::<module>"):
                    yield "wrong", key_name, "other", caller, target, [], ""
                    continue
                lines = call_lines(source, caller, target)
                category = source.category(caller, target, [], lines, True) if lines else source.other(target)
                if caller.endswith("::<module>") and lines:
                    category = "module-level"
                yield "wrong", key_name, category, caller, target, lines, ""
            for _ in record["unmapped"]:
                yield "wrong", key_name, "unmapped", symbol, "", [], ""


def right_answers(records, keys, edges, source):
    """(key, category) of every right answer the cell was asked for: the denominator."""
    for record in records:
        question, symbol = record["question"], record["symbol"]
        if question not in ("callers", "callees") or record["status"] != "ok":
            continue
        for key_name in table.keys_for(record["tool"]):
            for kind in truth.KINDS:
                for node in keys[key_name].answer(question, symbol, kind):
                    caller, target = (node, symbol) if question == "callers" else (symbol, node)
                    edge = edges[key_name][caller, target]
                    yield key_name, source.category(caller, target, edge["kinds"], edge["lines"],
                                                    (caller, target) in edges["static"])


def collect():
    query_meta = json.loads(table.QUERIES.with_suffix(".meta.json").read_text(encoding="utf-8"))
    cells, stopped = table.load_cells(query_meta["sha256"])
    corpus = common.load_corpus()
    counts, cases, skipped = Counter(), [], []
    for repo in table.REPOS:
        source = Source(common.clone_dir(corpus[repo]))
        keys = truth.load(repo)[1]
        edges = {name: edge_index(repo, name) for name in keys}
        for tool in table.ADAPTERS:
            records = cells.get((repo, tool))
            if records is None:
                continue
            if f"{repo}/{tool}" in stopped or score.flag_reason(records, {repo: keys}):
                skipped.append(f"{repo}/{tool}")
                continue
            records = [dict(r, tool=tool) for r in records]
            for key_name, category in right_answers(records, keys, edges, source):
                counts["expected", tool, key_name, category] += 1
            for what, key_name, category, caller, target, lines, _ in failures(records, keys, edges, source):
                counts[what, tool, key_name, category] += 1
                if target:
                    cases.append((what, repo, key_name, caller, target, tuple(sorted(lines)), category))
    return counts, cases, skipped


def render(counts, skipped):
    tools = list(table.ADAPTERS)
    out = ["# Track A failure taxonomy: Python", "", *table.provenance(), "",
           "Generated by `make track-a LANG=python`. Do not edit.", "",
           f"**Conflict of interest.** {table.EXTRA_ROW} was written by the author of this benchmark.", "",
           "Callers and callees only, all edge kinds. Each failure has the first category that applies:", ""]
    out += [f"- **{name}**: {what}" for name, what in RULES.items()]
    out += ["- **unmapped**: the answer is no function or class of the repository", ""]
    out += [hand_check(), ""]
    out += [f"Left out as flagged: {', '.join(skipped) or 'none'}. A tool's counts cover only the "
            "questions it supports and answered, so compare shares, not totals.", ""]
    for key in truth.KEYS:
        have = [t for t in tools if key in table.keys_for(t)]
        rows = [[name, *[f"{counts['miss', t, key, name]}/{counts['expected', t, key, name]}" for t in have]]
                for name in RULES if any(counts["expected", t, key, name] for t in have)]
        out += [f"## Missed right answers / right answers: {key} truth", "",
                table.table(["category", *map(table.label, have)], rows), ""]
        rows = [[name, *[counts["wrong", t, key, name] for t in have]]
                for name in [*RULES, "unmapped"] if any(counts["wrong", t, key, name] for t in have)]
        out += [f"## Wrong answers: {key} truth", "", table.table(["category", *map(table.label, have)], rows), ""]
    return "\n".join(out)


def hand_check():
    with open(HERE / "taxonomy_handcheck.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    agreed = sum(r["by_hand"] == r["script_at_check"] for r in rows)
    return (f"**Hand check:** on {len(rows)} failures drawn with a fixed seed, the script and a reading of the "
            f"source agreed on {agreed}. The reader was Claude, who also wrote the rules; no second person "
            "has checked them (`track_a/taxonomy_handcheck.csv`).")


def draw(cases):
    """30 distinct failures, fixed seed. A failure many tools share is one case."""
    return random.Random(SEED).sample(sorted(set(cases)), SAMPLE)


def main():
    counts, cases, skipped = collect()
    result = {"queries_sha256": table.query_hash(), "skipped": skipped, "counts": [list(k) + [v] for k, v in sorted(counts.items())],
              "hand_check_sample": draw(cases)}
    (table.RESULTS / "taxonomy.json").write_bytes((json.dumps(result, indent=1) + "\n").encode())
    table.DOC.with_name("track-a-python-taxonomy.md").write_bytes((render(counts, skipped) + "\n").encode())
    print(f"classified {sum(v for k, v in counts.items() if k[0] != 'expected')} failures "
          f"({len(set(cases))} distinct)")


if __name__ == "__main__":
    main()
