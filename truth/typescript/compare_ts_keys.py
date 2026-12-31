"""Compare TypeScript's two keys and write docs/results/typescript-keys.md.

    python truth/typescript/compare_ts_keys.py

The same page as Java's (truth/java/compare_keys.py, whose parts are used here), with the reasons
that fit TypeScript. It needs the clones in D:\\cgb-data: one reason looks at the source line.
"""
import collections
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "shared"), str(HERE.parent / "java")]

import compare_keys as java  # noqa: E402
import pipeline  # noqa: E402

DATA = pipeline.PROJECT / "truth" / "data" / "typescript"
PAGE = pipeline.PROJECT / "docs" / "results" / "typescript-keys.md"
RUNTIME_ONLY = {
    "override": "the static key has the declared method, and an implementation of it ran",
    "declared type": "the static key has the method of an interface or type, which has no body; this is the function behind it",
    "library": "library code or a built-in made the call (React, `map`)",
    "other name": "called under another name, such as a callback parameter; the static key has no target there",
    "own name": "the function's name is written at the call, but the static key could not follow it: a property or "
                "destructured name (`api.setState`), a parameter (`next()`), a name in brackets (`this[\"~request\"]`)",
    "NOT EXPLAINED": "the static key has another function of the same name there: read below",
}
STATIC_ONLY = {
    "caller never ran": "the tests never reach the caller",
    "override": "an implementation of the declared method ran instead",
    "no body": "the target is an interface or type method: what ran is the function behind it, or nothing",
    "component": "`<Component />`: the renderer runs it, so the runtime key has another caller",
    "own parameter": "a call to a parameter was credited to the function that declares it: **an error in the static key**",
    "callee never ran": "the caller ran, but nothing called this function",
    "not from here": "both ran, but this caller did not make this call: a branch or a handler not reached",
}


# The odd cases, read by hand on 2026-12-29.
READ = {
    ("src/jsx/dom/context.test.tsx::runner", "src/jsx/dom/context.ts::createContext"):
        "right: the parameter `createContext` is given this function in one of its two calls",
    ("src/router/reg-exp-router/prepared-router.test.ts::<module>", "src/router/reg-exp-router/matcher.ts::match.match"):
        "right: `match` replaces the router's method with this inner function at its first call",
}
HANDED_OVER = "These are real calls: the method is handed over as a value (`handler(event)`), which reading the source for its name does not show."


class Keys(java.Keys):
    def __init__(self, repo, data=DATA, source=None):
        super().__init__(repo, data)
        self.abstract = set(json.loads(pipeline.gzip.decompress((data / repo / "no_body.json.gz").read_bytes())))
        self.source, self.files = source, {}

    def written(self, caller, line, name):
        """Is `name` on that line of the caller's file?"""
        path = caller.split("::")[0]
        if path not in self.files:
            self.files[path] = (self.source / path).read_text(encoding="utf-8").split("\n")
        return re.search(rf"(?<![\w$]){re.escape(name)}(?![\w$])", self.files[path][line - 1]) is not None

    def why_runtime_only(self, edge):
        caller, callee = edge
        here = self.runtime[edge]
        if any((caller, up) in self.static for up in self.above.get(callee, ())):
            return "override"
        if "via_external" in here["kinds"]:
            return "library"
        name = java.simple(callee).strip('"')
        same_name = [b for (a, b), e in self.static.items() if a == caller and java.simple(b).strip('"') == name
                     and set(e["lines"]) & set(here["lines"])]
        if same_name:
            return "declared type" if set(same_name) <= self.abstract else "NOT EXPLAINED"
        return "own name" if any(self.written(caller, n, name) for n in here["lines"]) else "other name"

    def why_static_only(self, edge):
        caller, callee = edge
        if caller not in self.ran:
            return "caller never ran"
        if edge in self.ran_as:
            return "override"
        if callee in self.abstract:
            return "no body"
        if "jsx" in self.static[edge]["kinds"]:
            return "component"
        if callee not in self.ran:
            return "callee never ran"
        return "own parameter" if self.own_parameter(edge) else "not from here"

    def own_parameter(self, edge):
        """The target is the caller or a function around it, and its name is not on the line."""
        caller, callee = edge
        inside = caller == callee or caller.startswith(callee + ".")
        return inside and not any(self.written(caller, n, java.simple(callee)) for n in self.static[edge]["lines"])


def main():
    corpus = pipeline.load_corpus("typescript")
    keys = {r: Keys(r, source=pipeline.clone_dir("typescript", corpus[r])) for r in corpus}
    short, table = java.short, java.table
    runs, sizes, differing = [], [], []
    for r in corpus:
        meta, tests = (json.loads(pipeline.gzip.decompress((DATA / r / f"{n}.json.gz").read_bytes()))
                       for n in ("meta_runtime", "tests-summary"))
        counts = meta["counts"]
        runs.append([r, meta["commit"][:12], *("/".join(str(tests[k][v]) for v in ("passed", "failed", "skipped"))
                                               for k in ("untraced", "traced")), len(tests["differences"]),
                     f"{meta['untraced_run']['seconds']}s / {meta['traced_run']['seconds']}s",
                     ", ".join(meta["test_files_left_out"]) or "none", counts["dropped"].get("the caller's line number was lost", 0),
                     sum(counts["problems"].values())])
        differing += [f"- {r}: `{name}`: {' and '.join(before or ['missing'])} → {' and '.join(after or ['missing'])}"
                      for name, (before, after) in tests["differences"].items()]
        sizes.append([r, len(keys[r].static), len(keys[r].runtime), len(keys[r].both)])
    parts = ["# TypeScript: the two answer keys compared",
             "Generated by `truth/typescript/compare_ts_keys.py` from `truth/data/typescript`. Rules: `docs/truth-typescript.md`.",
             "**Conflict of interest.** prism, one of the benchmark's entries, was written by the author of this "
             "benchmark. It does not support TypeScript, and no tool's answer is used on this page.",
             "Truth files (SHA-256, first 12): " + "; ".join(f"{r}: " + ", ".join(
                 f"{n} {pipeline.sha256_file(DATA / r / f'{n}.jsonl.gz')[:12]}" for n in ("static", "runtime"))
                 for r in corpus),
             "## The test runs",
             table(["repo", "commit", "untraced pass/fail/skip", "traced pass/fail/skip", "tests that differ",
                    "Vitest time, untraced / traced", "test files left out", "calls dropped, line lost",
                    "calls seen while a stack text was written"], runs),
             *(["Tests that differ:\n\n" + "\n".join(differing)] if differing else []),
             "## Size", table(["repo", "static calls", "runtime calls", "in both"], sizes)]
    for title, reasons, found in (
            ("Calls only the runtime key has", RUNTIME_ONLY, {r: keys[r].runtime_only() for r in corpus}),
            ("Calls only the static key has", STATIC_ONLY, {r: keys[r].static_only() for r in corpus})):
        counts = {r: collections.Counter(found[r].values()) for r in corpus}
        parts += [f"## {title}", table(["why", *corpus, "meaning"],
                                       [[w, *(counts[r][w] for r in corpus), text] for w, text in reasons.items()])]
        odd = [(r, e) for r in corpus for e, w in found[r].items()
               if w == "NOT EXPLAINED" or w == "own parameter" and e[0] != e[1]]
        if odd:
            title = ("Not explained:" if reasons is RUNTIME_ONLY else "Errors in the static key, left as they are because "
                     "the key was final before this check. The others are a function said to call itself, which scoring ignores:")
            parts += [title + "\n\n" + "\n".join(
                f"- {r}: `{a}` → `{b}`" + (f" ({READ[a, b]})" if (a, b) in READ else "") for r, (a, b) in odd)]
    n, right, emitted, total, wrong, missed, library = java.hand_check(list(corpus), keys, HERE / "handcheck.csv")
    parts += ["## Against the hand-listed callers",
              f"{n} symbols were hand-checked for the static key, with {total} callers listed from the source. "
              f"The runtime key gives {emitted} callers that call directly, {right} of them on the list, and misses {len(missed)}. "
              f"It also gives {library} callers that reach the symbol only through library code, which the list does not have."]
    parts += ["Given but not on the list. " + HANDED_OVER + "\n\n" + "\n".join(
        f"- {r}: `{short(c)}` → `{short(s)}`" for r, s, c in wrong)] if wrong else []
    reasons = collections.Counter(STATIC_ONLY.get(why, why) for *_, why in missed)
    parts += ["On the list, but not recorded:\n\n" + table(["why", "callers"], reasons.most_common())] if missed else []
    PAGE.write_text("\n\n".join(parts) + "\n", encoding="utf-8", newline="\n")
    print("\n\n".join(parts[4:]))


if __name__ == "__main__":
    main()
