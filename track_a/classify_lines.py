"""Failure taxonomy for TypeScript and Java: why was a right answer missed, or a wrong one given?

    python track_a/classify_lines.py typescript|java

The Python version (classify.py) reads a syntax tree. This one reads the source line of each
call, which the key records: what stands before `.name(` says what kind of call it is. No tool
is run. Callers and callees only: a miss in impact or tests follows from a missed call edge.
Each failure gets the first category that applies, in the order of RULES.
"""
import csv
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "adapters")]

import run  # noqa: E402
import score  # noqa: E402
import table  # noqa: E402
import truth  # noqa: E402

COMMON_NAME = 5  # a short name defined in this many classes or files, or more
SAMPLE, SEED = 30, 20261228
RULES = {
    "module-level": "the caller is module-level code, or in Java a field initialiser or `static {}` block",
    "reference": "Java: a method reference (`Lib::over`), with no call",
    "jsx": "TypeScript: a component used as a JSX tag",
    "property": "TypeScript: reading a property, with no call",
    "ctor": "`new C()`, `super(...)` or `this(...)`",
    "import-alias": "TypeScript: the call uses another name than the target's (`import { x as y }`)",
    "re-export": "TypeScript: imported from a file that does not define it (a barrel file)",
    "overload": "Java: the target's class has several methods of that name; for a wrong answer also when "
                "another overload of the caller makes the call",
    "self-member": "a method of the caller's own class, called bare or on `this`",
    "inherited": "a method of a parent class or interface, called bare, on `this` or on `super`",
    "common-name": f"a method called on some object, with a name defined in {COMMON_NAME} or more places",
    "typed-member": "`x.m()` where x is a class, or its type is written nearby",
    "untyped-member": "`x.m()` where x's type is not written nearby, such as a chained call",
    "direct": "a plain name call",
    "other": "no call by that name in the caller",
}
HEADER = re.compile(r"\b(?:class|interface|enum|record)\s+(\w+)")
IMPORT = re.compile(r"import\s+(?:type\s+)?(?:\w+\s*,\s*)?\{([^}]*)\}\s*from\s*[\"']([^\"']+)[\"']")


def short_name(node):
    """`a.java::Lib.over(int)` -> over; a constructor -> its class; a class -> its name."""
    return truth.names_of(node)[1]


def owner(node):
    """The class a method is defined on, as an id without the member; "" for a plain function."""
    path, _, qualified = node.partition("::")
    qualified = re.sub(r"\(.*", "", qualified)
    return f"{path}::{qualified.rpartition('.')[0]}" if "." in qualified else ""


def last(node):
    return node.split("::")[-1].rsplit(".", 1)[-1]


def receiver(text, at):
    """What stands before the name at `at`: None (nothing), "new", "()" (a call's result) or `a.b`.
    `new Lib().run(` gives `Lib`: the type is written right there."""
    before = text[:at].rstrip()
    if re.search(r"\bnew(\s+[\w.]+\.)?$", before):
        return "new"
    if not before.endswith("."):
        return None
    before = before.rstrip(".?!").rstrip()
    built = re.search(r"\bnew\s+([\w.]+)\s*(?:<[^<>]*>)?\([^()]*\)$", before)
    if built:
        return built.group(1)
    found = re.search(r"[\w$]+(?:[?!]?\.[\w$]+)*$", before)
    return re.sub(r"[?!]", "", found.group(0)) if found else "()"


class Source:
    def __init__(self, language, root, symbols, overrides=()):
        self.language, self.root = language, Path(root)
        self.symbols = {s["id"]: s for s in symbols}
        self.text, self.imported = {}, {}
        self.classes = {i for i, s in self.symbols.items() if s["kind"] in ("class", "interface")}
        members = {(owner(i) or i.split("::")[0], short_name(i)) for i in self.symbols if i not in self.classes}
        self.defined = Counter(name for _, name in members)
        self.overloads = Counter(re.sub(r"\(.*", "", i) for i in self.symbols if "(" in i)
        self.parents = {}  # class name -> names after extends and implements
        for i in self.classes:
            path, line = i.split("::")[0], self.symbols[i]["line"]
            header = " ".join(self.lines(path)[line - 1:line + 5]).split("{")[0]
            while "<" in header and header != (header := re.sub(r"<[^<>]*>", "", header)):
                pass
            tail = re.split(r"\b(?:extends|implements)\b", header)[1:]
            self.parents.setdefault(last(i), set()).update(
                n.strip().rsplit(".", 1)[-1] for part in tail for n in part.split(",") if n.strip())

    def lines(self, path):
        if path not in self.text:
            file = self.root / path
            self.text[path] = file.read_text(encoding="utf-8", errors="replace").splitlines() if file.exists() else []
        return self.text[path]

    def ancestors(self, name):
        seen, todo = set(), [name]
        while todo:
            for parent in self.parents.get(todo.pop(), ()):
                if parent not in seen:
                    seen.add(parent)
                    todo.append(parent)
        return seen

    def span(self, node):
        s = self.symbols.get(node)
        return (s.get("start", s["line"]), s["end"]) if s else (1, len(self.lines(node.split("::")[0])))

    def imports(self, path):
        """TypeScript: local name -> (original name, the file the import points at or None)."""
        if path in self.imported:
            return self.imported[path]
        found = self.imported[path] = {}
        for names, module in IMPORT.findall("\n".join(self.lines(path))):
            for item in names.split(","):
                parts = item.replace("type ", "").split(" as ")
                if parts[0].strip():
                    found[parts[-1].strip()] = (parts[0].strip(), self.module_file(path, module))
        return found

    def module_file(self, path, module):
        """The file an import points at. A package name (`zustand`, `h3`) gives the name itself:
        inside the repository it can only be the repository's own entry file."""
        if not module.startswith("."):
            return module
        parts = []
        for p in (PurePosixPath(path).parent / module).parts:
            parts = parts[:-1] if p == ".." else parts + [p] if p != "." else parts
        base = "/".join(parts)
        stem = re.sub(r"\.(js|jsx|mjs|ts|tsx|mts)$", "", base)
        for name in (base, *(stem + e for e in (".ts", ".tsx", ".mts", "/index.ts", "/index.tsx"))):
            if name.endswith(("ts", "tsx")) and (self.root / name).is_file():
                return name
        return None

    def names_for(self, path, target):
        """The target's name, and the names this file imports it under."""
        short = short_name(target)
        if self.language != "typescript":
            return [short]
        return [short, *(local for local, (original, _) in self.imports(path).items()
                         if original == short and local != short)]

    def sites(self, caller, target, lines):
        """(name used, receiver) of every call by the target's name on these lines."""
        path = caller.split("::")[0]
        text = self.lines(path)
        for number in lines:
            for name in self.names_for(path, target):
                for m in re.finditer(rf"(?<![\w$]){re.escape(name)}\s*(?:<[^()]*>)?\s*\(", text[number - 1]):
                    line = text[number - 1]
                    above = text[number - 2] if number > 1 and not line[:m.start()].strip(" .?!\t") else ""
                    yield name, receiver(above.split("//")[0].rstrip() + line, m.start() + len(above.split("//")[0].rstrip()))

    def call_lines(self, caller, target):
        start, end = self.span(caller)
        return [n for n in range(start, end + 1) if any(self.sites(caller, target, [n]))
                and not self.is_definition(caller, target, n)]

    def is_definition(self, caller, target, number):
        path = caller.split("::")[0]
        return any(s["line"] == number and short_name(i) == short_name(target)
                   for i, s in self.symbols.items() if i.startswith(path + "::"))

    def typed(self, caller, name):
        """Is the type of `name` written or constructed in the caller, or for a field in its class?"""
        if name[:1].isupper():
            return True
        field = name.startswith("this.")
        name = name.removeprefix("this.")
        if "." in name:
            return False
        path = caller.split("::")[0]
        for scope in ([] if field else [caller]) + [owner(caller)]:
            if scope in self.symbols:
                start, end = self.span(scope)
                body = "\n".join(self.lines(path)[start - 1:end])
                word = re.escape(name)
                if self.language == "java":
                    patterns = (rf"[A-Z]\w*(?:<[^;=()]*>)?(?:\[\]|\.\.\.)?\s+{word}\b", rf"\bvar\s+{word}\s*=\s*new\b")
                else:
                    patterns = (rf"\b{word}[?!]?\s*:\s*[A-Z]", rf"\b{word}\s*(?::[^=]*)?=\s*new\s")
                if any(re.search(p, body) for p in patterns):
                    return True
        return False

    def sibling(self, caller, target):
        """No such call in the caller. Java: does another overload of the caller make it?"""
        name = re.sub(r"\(.*", "(", caller)
        others = [i for i in self.symbols if i.startswith(name) and i != caller] if "(" in caller else []
        return "overload" if any(self.call_lines(o, target) for o in others) else "other"

    def category(self, caller, target, kinds, lines):
        if "module" in kinds or caller.endswith(("::<module>", ".<clinit>", ".<initializer>")):
            return "module-level"
        if kinds == ["reference"]:
            return "reference"
        if kinds and set(kinds) <= {"jsx", "property"}:
            return "jsx" if "jsx" in kinds else "property"
        if target in self.classes or score.constructed_class(target):
            return "ctor"
        path, target_path = caller.split("::")[0], target.split("::")[0]
        found = list(self.sites(caller, target, lines))
        if not found:
            return "other"
        name, before = found[0]
        if self.language == "typescript" and before is None:
            original, module = self.imports(path).get(name, (name, None))
            if original != name:
                return "import-alias"
            if module and module != target_path:
                return "re-export"
        if self.overloads[re.sub(r"\(.*", "", target)] > 1:
            return "overload"
        mine, theirs = owner(caller), owner(target)
        if theirs and before in (None, "this", "super"):
            if theirs == mine:
                return "self-member"
            if last(theirs) in self.ancestors(last(mine)):
                return "inherited"
            if before is None:  # Java: an outer class's method or a static import
                return "direct"
        if before is None:
            return "direct"
        if self.defined[short_name(target)] >= COMMON_NAME:
            return "common-name"
        return "typed-member" if before != "()" and self.typed(caller, before) else "untyped-member"


def failures(record, key, edges, source):
    """(what, category, caller, target, lines) for one answered question."""
    question, symbol = record["question"], record["symbol"]
    pair = (lambda n: (n, symbol)) if question == "callers" else (lambda n: (symbol, n))
    answer, expected = score.adjusted(record, key)
    given = answer | set(record["answer"])
    for a in record["answer"]:
        given |= score.initialisers_meant(a, question, symbol, key)
    every = set().union(*(key.answer(question, symbol, k) for k in truth.KINDS_OF[key.language]))
    for node in sorted(every):
        caller, target = pair(node)
        edge = edges[caller, target]
        category = source.category(caller, target, edge["kinds"], edge["lines"])
        yield "expected", category, caller, target, edge["lines"]
        if node not in given:
            yield "miss", category, caller, target, edge["lines"]
    for node in sorted(answer - expected):
        caller, target = pair(node)
        lines = source.call_lines(caller, target)
        category = source.category(caller, target, [], lines) if lines else source.sibling(caller, target)
        yield "wrong", category, caller, target, lines
    for _ in record["unmapped"]:
        yield "wrong", "unmapped", symbol, "", []


def collect(language):
    query_meta = json.loads(table.QUERIES.with_suffix(".meta.json").read_text(encoding="utf-8"))
    cells, stopped = table.load_cells(query_meta["sha256"])
    counts, cases, skipped = Counter(), set(), []
    for repo in table.REPOS:
        symbols, keys = truth.load(repo, language=language)
        edges = {(e["from"], e["to"]): e for e in truth.read_jsonl(truth.data_dir(language) / repo / "static.jsonl.gz")}
        source = Source(language, run.source_of(repo), symbols)
        for tool, cls in table.ADAPTERS.items():
            if "static" not in table.keys_for(tool) or not cls.supports_in(language):
                continue  # Serena: failures are read from the static key, which would be circular
            records = cells.get((repo, tool))
            if records is None or f"{repo}/{tool}" in stopped or score.flag_reason(records, {repo: keys}):
                skipped.append(f"{repo}/{tool}")
                continue
            for record in records:
                if record["question"] in ("callers", "callees") and record["status"] == "ok":
                    for what, category, caller, target, lines in failures(record, keys["static"], edges, source):
                        counts[what, tool, category] += 1
                        if what != "expected" and target:
                            cases.add((what, repo, caller, target, tuple(lines), category))
    return counts, cases, skipped


def hand_check(language):
    path = HERE / f"taxonomy_handcheck_{language}.csv"
    if not path.exists():
        return "**Hand check:** not done yet."
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    agreed = sum(r["by_hand"] == r["script_at_check"] for r in rows)
    return (f"**Hand check:** on {len(rows)} failures drawn with a fixed seed, the script and a reading of the "
            f"source agreed on {agreed}. The reader was Claude, who also wrote the rules; no second person "
            f"has checked them (`track_a/{path.name}`). The rules were corrected afterwards where the reading "
            "showed them wrong, so that agreement is from before the correction.")


def render(language, counts, skipped):
    tools = [t for t in table.ADAPTERS if any(k[1] == t for k in counts)]
    names = [n for n in RULES if any(k[2] == n for k in counts)]
    out = [f"# Track A failure taxonomy: {table.TITLES[language]}", "", *table.provenance(), "",
           f"Generated by `python track_a/classify_lines.py {language}`. Do not edit.", "",
           f"**Conflict of interest.** {table.EXTRA_ROW} was written by the author of this benchmark.", "",
           "Static key only. Callers and callees only, all edge kinds. Each failure has the first category "
           "that applies. Java and TypeScript categories are read from the source line, Python's from a "
           "syntax tree, so compare shares across languages with care.", ""]
    out += [f"- **{n}**: {RULES[n]}" for n in names]
    out += ["- **unmapped**: the answer fits no single symbol of the repository", "", hand_check(language), "",
            f"Not included (not run, or flagged): {', '.join(skipped) or 'none'}. A tool's counts cover only the "
            "questions it supports and answered, so compare shares, not totals.", "",
            "## Missed right answers / right answers", "",
            table.table(["category", *map(table.label, tools)],
                        [[n, *[f"{counts['miss', t, n]}/{counts['expected', t, n]}" for t in tools]]
                         for n in names if any(counts["expected", t, n] for t in tools)]), "",
            "## Wrong answers", "",
            table.table(["category", *map(table.label, tools)],
                        [[n, *[counts["wrong", t, n] for t in tools]]
                         for n in [*names, "unmapped"] if any(counts["wrong", t, n] for t in tools)])]
    return "\n".join(out)


def main(language):
    table.use_language(language)
    run.use_language(language)
    counts, cases, skipped = collect(language)
    sample = random.Random(SEED).sample(sorted(cases), min(SAMPLE, len(cases)))
    result = {"queries_sha256": table.query_hash(), "skipped": skipped,
              "counts": [[*k, v] for k, v in sorted(counts.items())], "hand_check_sample": sample}
    (table.RESULTS / "taxonomy.json").write_bytes((json.dumps(result, indent=1) + "\n").encode())
    page = table.DOC.with_name(f"track-a-{language}-taxonomy.md")
    page.write_bytes((render(language, counts, skipped) + "\n").encode())
    print(f"{language}: {sum(v for k, v in counts.items() if k[0] != 'expected')} failures, "
          f"{len(cases)} distinct; not included: {skipped or 'none'}")


if __name__ == "__main__":
    main(sys.argv[1])
