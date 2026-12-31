"""Compare Java's two keys and write docs/results/java-keys.md.

    python truth/java/compare_keys.py

For every repo that has been traced: how many calls each key has, why the runtime key has calls the
static one lacks, and the other way round. It then checks the runtime key against the callers that
were listed by hand for the static key (handcheck.csv).
"""
import collections
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "shared"))

import pipeline  # noqa: E402

DATA = pipeline.PROJECT / "truth" / "data" / "java"
PAGE = pipeline.PROJECT / "docs" / "results" / "java-keys.md"
RUNTIME_ONLY = {
    "override": "the static key has the declared method, and an override of it ran",
    "library": "library code or reflection made the call",
    "outside type": "called through a type declared outside the repo (List, Map.Entry, a lambda parameter), "
                    "or by syntax with no call written (for-each, string +)",
    "NOT EXPLAINED": "the static key misses it, or the tracer is wrong: read below",
}
STATIC_ONLY = {
    "caller never ran": "the tests never reach the caller",
    "override": "an override of the declared method ran instead",
    "reference": "a method reference: the call happens elsewhere, or never",
    "abstract": "the declared method has no body; what ran is a lambda or an anonymous class (no id of its own), or nothing",
    "callee never ran": "the caller ran, but nothing called this method",
    "not from here": "both ran, but this caller did not make this call: a branch not taken, or a miss",
}


def declarations(overrides):
    """{method: every method it overrides or implements, at any distance}."""
    direct = collections.defaultdict(set)
    for row in overrides:
        direct[row["implementation"]].add(row["declared"])
    found = {}
    for method in direct:
        seen, todo = set(), [method]
        while todo:
            for up in direct.get(todo.pop(), ()):
                if up not in seen:
                    seen.add(up)
                    todo.append(up)
        found[method] = seen
    return found


def simple(node):
    """`a/B.java::B.c(int)` -> `c`."""
    return node.split("::", 1)[-1].split("(")[0].rsplit(".", 1)[-1]


class Keys:
    def __init__(self, repo, data=DATA):
        def rows(name):
            return pipeline.read_jsonl(data / repo / f"{name}.jsonl.gz")

        self.static = {(e["from"], e["to"]): e for e in rows("static")}
        self.runtime = {(e["from"], e["to"]): e for e in rows("runtime")}
        self.above = declarations(rows("overrides"))
        self.abstract = {s["id"] for s in rows("symbols") if s.get("abstract")}
        # A method ran if it was entered under a test, or called, or made a call itself.
        self.ran = ({r["function"] for r in rows("tests_covering")}
                    | {node for edge in self.runtime for node in edge})
        self.both = self.static.keys() & self.runtime.keys()
        self.ran_as = {(a, up) for a, b in self.runtime for up in self.above.get(b, ())}

    def why_runtime_only(self, edge):
        caller, callee = edge
        if any((caller, up) in self.static for up in self.above.get(callee, ())):
            return "override"
        if "via_external" in self.runtime[edge]["kinds"]:
            return "library"
        # `new C()` always names its class. For a call: does the static key have another method of
        # this name on this line? If not, the name written there was resolved outside the repo.
        same_name = any(a == caller and simple(b) == simple(callee) and set(e["lines"]) & set(self.runtime[edge]["lines"])
                        for (a, b), e in self.static.items())
        return "NOT EXPLAINED" if same_name or "ctor" in self.runtime[edge]["kinds"] else "outside type"

    def why_static_only(self, edge):
        caller, callee = edge
        if caller not in self.ran:
            return "caller never ran"
        if edge in self.ran_as:
            return "override"
        if self.static[edge]["kinds"] == ["reference"]:
            return "reference"
        if callee in self.abstract:
            return "abstract"
        return "not from here" if callee in self.ran else "callee never ran"

    def runtime_only(self):
        return {e: self.why_runtime_only(e) for e in sorted(self.runtime.keys() - self.static.keys())}

    def static_only(self):
        return {e: self.why_static_only(e) for e in sorted(self.static.keys() - self.runtime.keys())}


def hand_check(repos, keys, listed_by_hand=HERE / "handcheck.csv"):
    """The runtime key against the callers listed by hand. The list has the calls written in the
    source, so calls made by library code are counted apart, and the misses get a reason."""
    with open(listed_by_hand, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r["repo"] in repos and r["caller"] != "(open)"]
    listed = collections.defaultdict(set)
    for r in rows:
        listed[r["repo"], r["symbol"]] |= set() if r["caller"].startswith("(") else {r["caller"]}
    right = emitted = total = 0
    wrong, missed, library = [], [], 0
    for (repo, symbol), true in listed.items():
        edges = {a: e["kinds"] for (a, b), e in keys[repo].runtime.items() if b == symbol}
        library += sum("via_external" in kinds and a not in true for a, kinds in edges.items())
        said = {a for a, kinds in edges.items() if a in true or "via_external" not in kinds}
        right, emitted, total = right + len(said & true), emitted + len(said), total + len(true)
        wrong += [(repo, symbol, c) for c in sorted(said - true)]
        missed += [(repo, symbol, c, keys[repo].why_static_only((c, symbol)) if (c, symbol) in keys[repo].static
                    else "not in the static key either") for c in sorted(true - said)]
    return len(listed), right, emitted, total, wrong, missed, library


def table(header, rows):
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in [header, ["---"] * len(header), *rows])


def short(node):
    return node.split("::", 1)[1].replace("|", "\\|")


def main():
    corpus = pipeline.load_corpus("java")
    repos = [n for n in corpus if (DATA / n / "runtime.jsonl.gz").exists()]
    keys = {r: Keys(r) for r in repos}
    runs, sizes = [], []
    for r in repos:
        meta = json.loads(pipeline.gzip.open(DATA / r / "meta_runtime.json.gz", "rt", encoding="utf-8").read())
        tests = json.loads(pipeline.gzip.open(DATA / r / "tests-summary.json.gz", "rt", encoding="utf-8").read())
        runs.append([r, meta["commit"][:12], *("/".join(str(tests[k][v]) for v in ("passed", "failed", "skipped"))
                                               for k in ("untraced", "traced")), len(tests["differences"]),
                     f"{meta['untraced_run']['seconds']}s / {meta['traced_run']['seconds']}s",
                     len(meta["counts"]["not_matched"])])
        k = keys[r]
        sizes.append([r, len(k.static), len(k.runtime), len(k.both)])
    parts = ["# Java: the two answer keys compared",
             "Generated by `truth/java/compare_keys.py` from `truth/data/java`. Rules: `docs/truth-java.md`.",
             "**Conflict of interest.** prism, one of the benchmark's entries, was written by the author of this "
             "benchmark. No tool's answer is used on this page.",
             "Truth files (SHA-256, first 12): " + "; ".join(f"{r}: " + ", ".join(
                 f"{n} {pipeline.sha256_file(DATA / r / f'{n}.jsonl.gz')[:12]}" for n in ("static", "runtime"))
                 for r in repos),
             f"Traced so far: {', '.join(repos)}. Not traced yet: {', '.join(n for n in corpus if n not in repos) or 'none'}.",
             "## The test runs",
             table(["repo", "commit", "untraced pass/fail/skip", "traced pass/fail/skip", "tests that differ",
                    "Maven time, untraced / traced", "methods not matched"], runs),
             "## Size", table(["repo", "static calls", "runtime calls", "in both"], sizes)]
    for title, reasons, found in (
            ("Calls only the runtime key has", RUNTIME_ONLY, {r: keys[r].runtime_only() for r in repos}),
            ("Calls only the static key has", STATIC_ONLY, {r: keys[r].static_only() for r in repos})):
        counts = {r: collections.Counter(found[r].values()) for r in repos}
        parts += [f"## {title}", table(["why", *repos, "meaning"],
                                       [[w, *(counts[r][w] for r in repos), text] for w, text in reasons.items()])]
        odd = [(r, e) for r in repos for e, w in found[r].items() if w == "NOT EXPLAINED"]
        parts += ["Not explained:\n\n" + "\n".join(f"- {r}: `{short(a)}` → `{short(b)}`" for r, (a, b) in odd)] if odd else []
    n, right, emitted, total, wrong, missed, library = hand_check(repos, keys)
    parts += ["## Against the hand-listed callers",
              f"{n} symbols of the static key's hand-check are in these repos, with {total} callers listed from the source. "
              f"The runtime key gives {emitted} callers that call directly, {right} of them on the list, and misses {len(missed)}. "
              f"It also gives {library} callers that reach the symbol only through library code (Spring, Hibernate). "
              "Those are not written in the source, so the list does not have them."]
    parts += ["Given but not on the list:\n\n" + "\n".join(f"- {r}: `{short(c)}` → `{short(s)}`" for r, s, c in wrong)] if wrong else []
    parts += ["On the list, but not recorded:\n\n"
              + "\n".join(f"- {r}: `{short(c)}` → `{short(s)}`: {STATIC_ONLY.get(why, why)}"
                          for r, s, c, why in missed)] if missed else []
    PAGE.write_text("\n\n".join(parts) + "\n", encoding="utf-8", newline="\n")
    print("\n\n".join(parts[5:]))


if __name__ == "__main__":
    main()
