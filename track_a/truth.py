"""What each answer key says the right answer is (Phase 2 plan, section 3).

Read from the published copies in truth/data/<language>, so anyone can re-score. Every language
has a static and a runtime key.
"""
import gzip
import hashlib
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT / "truth" / "data" / "python"
KEYS = ("static", "runtime")
KINDS = ("headline", "decorator", "module", "via_external", "property")
# Per language: its keys, and the kinds scored apart from the headline.
KEYS_OF = {"python": KEYS, "typescript": KEYS, "java": KEYS}
KINDS_OF = {"python": KINDS, "typescript": (*KINDS, "jsx"), "java": (*KINDS, "reference")}
# Which targets are properties (make_properties.py): the keys do not say.
PROPERTIES = PROJECT / "track_a" / "properties" / "python.json"


def read_jsonl(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def data_dir(language):
    return DATA.parent / language


def is_test_file(path, language="python"):
    name = path.rsplit("/", 1)[-1]
    if language == "typescript":  # Vitest's default; helpers beside the tests are not tests
        return ".test." in name or ".spec." in name
    if language == "java":  # Maven's layout
        return path.startswith("src/test/") or "/src/test/" in path
    return (path.startswith(("tests/", "typing_tests/")) or "/tests/" in path
            or name.startswith("test_") or name == "conftest.py")


def names_of(symbol_id):
    """(qualname, name) a tool is asked by. Java ids carry a signature, `Lib.over(int)`, and a
    constructor is `Lib.<init>(int)`: tools know those as `Lib.over` and `Lib.Lib`."""
    qualified = symbol_id.split("::", 1)[1]
    if qualified.endswith(")") and "(" in qualified:  # Java
        qualified = qualified[:qualified.index("(")]
        owner, _, name = qualified.rpartition(".")
        if name == "<init>":
            qualified = f"{owner}.{owner.rsplit('.', 1)[-1]}"
    return qualified, qualified.rsplit(".", 1)[-1]


def is_test_function(node):
    path, name = node.split("::", 1)
    return is_test_file(path) and name.rsplit(".", 1)[-1].startswith("test")


def kind_of(edge, properties=()):
    """Headline is a plain call or constructor; the other kinds are scored apart. An edge
    into a property is a read of it (`response.text`), with no call written."""
    for kind in ("via_external", "decorator", "module"):
        if kind in edge["kinds"]:
            return kind
    if edge["kinds"] and set(edge["kinds"]) <= {"jsx", "property"}:  # TypeScript says which
        return "jsx" if "jsx" in edge["kinds"] else "property"
    if edge["kinds"] == ["reference"]:  # Java: a method reference, `Lib::over`, with no call
        return "reference"
    return "property" if edge["to"] in properties else "headline"


class Truth:
    """One key (static or runtime) for one repository."""

    def __init__(self, edges, covering=None, properties=(), language="python", overrides=(),
                 test_methods=(), no_body=None):
        self.into, self.out_of = {}, {}
        self.language = language
        self.test_methods = set(test_methods)  # Java: methods the symbol list marks as tests
        # Java's and TypeScript's runtime keys name the method that ran, so a call written against a
        # parent's method shows up under the override, and one to a method with no body not at all.
        self.names_what_ran = no_body is not None
        self.no_body = set(no_body or ())
        self.implementations, self.declarations = {}, {}  # from TypeScript's overrides list
        for row in overrides:
            self.implementations.setdefault(row["declared"], set()).add(row["implementation"])
            self.declarations.setdefault(row["implementation"], set()).add(row["declared"])
        for e in edges:
            if e["from"] == e["to"]:
                continue
            kind = kind_of(e, properties)
            self.into.setdefault(e["to"], {}).setdefault(kind, set()).add(e["from"])
            self.out_of.setdefault(e["from"], {}).setdefault(kind, set()).add(e["to"])
        self.any_into = {t: set().union(*kinds.values()) for t, kinds in self.into.items()}
        self.covering = covering

    def answer(self, question, symbol, kind="headline"):
        if question == "callers":
            found = self.into.get(symbol, {}).get(kind, set())
        elif question == "callees":
            found = self.out_of.get(symbol, {}).get(kind, set())
        elif question == "impact2":
            first = self.into.get(symbol, {}).get("headline", set())
            found = first.union(*(self.into.get(c, {}).get("headline", set()) for c in first))
            found = {c for c in found if not c.endswith("::<module>")}
        else:
            found = self.tests(symbol)
        return found - {symbol}

    def impact_with_property(self, symbol):
        """impact2 when a property read counts as a step: what scoring sets aside."""
        def step(node):
            kinds = self.into.get(node, {})
            return set().union(*(kinds.get(k, set()) for k in ("headline", "property", "jsx")))

        first = step(symbol)
        found = first.union(*(step(c) for c in first))
        return {c for c in found if not c.endswith("::<module>")} - {symbol}

    def tests(self, symbol):
        if self.covering is not None:
            return set(self.covering.get(symbol, ()))
        seen, todo = set(), [symbol]
        while todo:
            for caller in self.any_into.get(todo.pop(), ()):
                if caller not in seen:
                    seen.add(caller)
                    todo.append(caller)
        return self.as_tests(seen)

    def as_tests(self, nodes):
        """What the tests question counts: test functions in Python, test files in TypeScript,
        test methods (@Test and the like, docs/truth-java.md) in Java."""
        if self.language == "java":
            return nodes & self.test_methods
        if self.language == "typescript":
            files = {node.split("::")[0] for node in nodes}
            return {f for f in files if is_test_file(f, self.language)}
        return {node for node in nodes if is_test_function(node)}


def read_covering(folder):
    return {r["function"]: r["tests"] for r in read_jsonl(folder / "tests_covering.jsonl.gz")}


def load(repo, data=None, language="python", typescript_runtime=False):
    """(symbols, {key: Truth}) for one repository. TypeScript's runtime key must be asked for: Track B
    was registered before it existed, and its locked scripts call this and must grade as they did."""
    folder = (data or data_dir(language)) / repo
    symbols = read_jsonl(folder / "symbols.jsonl.gz")
    for s in symbols:
        # From the `def` line: a call in a decorator belongs to the code around the function.
        s.setdefault("start", s["line"])
    if language in ("typescript", "java"):
        overrides = read_jsonl(folder / "overrides.jsonl.gz")
        tests = {s["id"] for s in symbols if s.get("test")}
        keys = {"static": Truth(read_jsonl(folder / "static.jsonl.gz"), language=language,
                                overrides=overrides, test_methods=tests)}
        if language == "java" or typescript_runtime:
            no_body = ({s["id"] for s in symbols if s.get("abstract")} if language == "java" else
                       json.loads(gzip.decompress((folder / "no_body.json.gz").read_bytes())))
            keys["runtime"] = Truth(
                read_jsonl(folder / "runtime.jsonl.gz"), read_covering(folder), language=language,
                overrides=overrides, test_methods=tests, no_body=no_body)
        return symbols, keys
    covering = read_covering(folder)
    listed = json.loads(PROPERTIES.read_text(encoding="utf-8")).get(repo, {})
    properties = set(listed.get("properties", ()))
    return symbols, {
        "static": Truth(read_jsonl(folder / "static.jsonl.gz"), properties=properties),
        "runtime": Truth(read_jsonl(folder / "runtime.jsonl.gz"), covering, properties),
    }


def file_hashes(repo, data=None, language="python"):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(((data or data_dir(language)) / repo).glob("*.gz"))
            if not p.name.startswith("meta")}


if __name__ == "__main__":
    for name in sys.argv[1:]:
        symbols, keys = load(name)
        print(name, len(symbols), {k: len(t.into) for k, t in keys.items()})
