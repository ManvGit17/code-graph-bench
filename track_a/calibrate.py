"""Calibration against PipesHub's benchmark on requests (plan, section 9).

Needs their data-v1 files unpacked under D:/cgb-data/calibration/pipeshub/ (MIT licence;
github.com/pipeshub-ai/codegraph-bench). Their scoring is re-implemented here from its source.

1. Do we read their data right? Recompute their published CALLS figures from their raw edges.
2. Do the two keys agree? Their SCIP calls against our pyright static edges.
3. Do the two pipelines agree? On the symbols we asked about, score their exported edges and
   our query answers against their key.
"""
import csv
import hashlib
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "adapters"), str(HERE.parent / "truth" / "python")]

import table  # noqa: E402
import truth  # noqa: E402

DATA = Path("D:/cgb-data/calibration/pipeshub")
TOOLS = {"graphify": ("graphify", "0.9.92"), "codebase-memory-mcp": ("cbm", "0.12.0")}
SAMPLE, SEED = 20, 20261220


def endpoint(text):
    """`p.py::method:C.m#2` -> `p.py::C.m`; a bare path (module-level code) stays."""
    path, separator, name = text.partition("::")
    if not separator:
        return path
    return f"{path}::{re.sub(r'#[0-9]+(?=[.]|$)', '', name.partition(':')[2])}"


def their_spelling():
    """Inside a class their names leave out enclosing functions ("a function is not a
    container"): our `C.method.inner` is their `C.inner`. A function nested in a plain function
    keeps its parent, as in their edges. Returns a function applying that to our ids."""
    symbols = truth.read_jsonl(truth.DATA / "requests" / "symbols.jsonl.gz")
    functions = {s["id"] for s in symbols if s["kind"] != "class"}

    def spell(node):
        path, separator, name = node.partition("::")
        if not separator:
            return node
        parts = name.split(".")
        if all(f"{path}::{'.'.join(parts[:i + 1])}" in functions for i in range(len(parts) - 1)):
            return node
        kept = [p for i, p in enumerate(parts[:-1]) if f"{path}::{'.'.join(parts[:i + 1])}" not in functions]
        return f"{path}::{'.'.join([*kept, parts[-1]])}"

    return spell


def read_calls(path, files, shadowed):
    """Their scope: CALLS from a file the key covers, without builtin-shadowing names."""
    found = set()
    for row in truth.read_jsonl(path):
        source, target = endpoint(row["from"]), endpoint(row["to"])
        if row["rel"] == "CALLS" and source.split("::")[0] in files and not (
                "::" in target and target.rsplit(".", 1)[-1].split("::")[-1] in shadowed):
            found.add((source, target))
    return found


def our_key(files, shadowed, spell):
    """Our static edges in their spelling, with our kind for each."""
    edges = {}
    properties = set(json.loads(truth.PROPERTIES.read_text(encoding="utf-8"))["requests"]["properties"])
    for row in truth.read_jsonl(truth.DATA / "requests" / "static.jsonl.gz"):
        source = spell(row["from"].removesuffix("::<module>"))
        target = spell(row["to"])
        if source.split("::")[0] in files and source != target \
                and target.rsplit(".", 1)[-1].split("::")[-1] not in shadowed:
            kind = truth.kind_of(row, properties)
            edges[source, target] = kind if kind != "headline" else (
                "ctor" if "ctor" in row["kinds"] else "call")
    return edges


def prf(got, expected):
    tp = len(got & expected)
    return {"tp": tp, "fp": len(got) - tp, "fn": len(expected) - tp,
            "precision": tp / len(got) if got else None, "recall": tp / len(expected) if expected else None}


def queried(records, edges, files, spell):
    """(question, symbol, other end) for every callers/callees question we asked of a symbol in scope."""
    asked = [(r["question"], spell(r["symbol"])) for r in records
             if r["question"] in ("callers", "callees") and r["symbol"].split("::")[0] in files]
    callers, callees = {}, {}
    for source, target in edges:
        callers.setdefault(target, set()).add(source)
        callees.setdefault(source, set()).add(target)
    return {(q, s, other) for q, s in asked
            for other in (callers if q == "callers" else callees).get(s, set()) - {s}}


def our_answers(records, files, spell):
    """Our answers in the same form and scope. An unmapped callee is an answer too."""
    found = set()
    for r in records:
        if r["question"] not in ("callers", "callees") or r["symbol"].split("::")[0] not in files:
            continue
        nodes = list(r["answer"]) + (r["unmapped"] if r["question"] == "callees" else [])
        for node in nodes:
            node = spell(node.removesuffix("::<module>"))
            symbol = spell(r["symbol"])
            source = node if r["question"] == "callers" else symbol
            if node != symbol and source.split("::")[0] in files:
                found.add((r["question"], symbol, node))
    return found


def shown(cell):
    return [f"{cell['precision']:.2f}", f"{cell['recall']:.2f}", cell["tp"], cell["fp"], cell["fn"]]


def main():
    unpacked = DATA / "unpacked"
    key_dir = unpacked / "truth" / "requests"
    files = {f["path"] for f in truth.read_jsonl(key_dir / "files.jsonl")}
    shadowed = set(json.loads((key_dir / "shadowed.json").read_text()))
    theirs = read_calls(key_dir / "edges.jsonl", files, shadowed)
    spell = their_spelling()
    ours = our_key(files, shadowed, spell)
    result = {"queries_sha256": table.query_hash(), "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in sorted((DATA / "download").iterdir())},
              "their_calls": len(theirs), "our_calls": len(ours), "both": len(theirs & set(ours)),
              "only_theirs": sorted(theirs - set(ours)),
              "only_ours": sorted([*e, ours[e]] for e in set(ours) - theirs), "tools": {}}
    for tool, (folder, version) in TOOLS.items():
        exported = read_calls(unpacked / "bench" / "work-v2" / folder / "requests.edges.jsonl", files, shadowed)
        published = json.loads((DATA / "download" / f"report-{folder}.json").read_text())
        published = published["edges"]["by_relation"]["CALLS"]
        recomputed = prf(exported, theirs)
        records = truth.read_jsonl(table.RESULTS / "requests" / tool / "answers.jsonl")
        expected = queried(records, theirs, files, spell)
        result["tools"][tool] = {
            "their_version": version, "published": published, "recomputed": recomputed,
            "reproduced": all(published[k] == recomputed[k] for k in ("tp", "fp", "fn")),
            "asked_their_export": prf(queried(records, exported, files, spell), expected),
            "asked_our_answers": prf(our_answers(records, files, spell), expected)}
    disagreements = sorted([("only theirs", *e) for e in theirs - set(ours)]
                           + [("only ours", *e) for e in set(ours) - theirs])
    result["sample"] = random.Random(SEED).sample(disagreements, min(SAMPLE, len(disagreements)))
    (table.RESULTS / "calibration.json").write_bytes((json.dumps(result, indent=1) + "\n").encode())
    table.DOC.with_name("calibration-pipeshub.md").write_bytes((render(result) + "\n").encode())
    for tool, cell in result["tools"].items():
        print(tool, "reproduced" if cell["reproduced"] else "NOT reproduced")
    print(f"keys: {result['both']} shared, {len(result['only_theirs'])} only theirs, "
          f"{len(result['only_ours'])} only ours")


def render(result):
    lock = table.tomllib.loads((truth.PROJECT / "tools.lock.toml").read_text(encoding="utf-8"))["tools"]
    header = ["precision", "recall", "right", "wrong", "missed"]
    out = ["# Calibration against PipesHub's benchmark: requests", "",
           "Generated by `track_a/calibrate.py`. Do not edit.", "",
           f"**Conflict of interest.** {table.EXTRA_ROW} was written by the author of this benchmark. It is not part "
           "of this comparison.", "",
           "Source: [pipeshub-ai/codegraph-bench](https://github.com/pipeshub-ai/codegraph-bench) release "
           "`data-v1`, MIT licence. PipesHub grades its own tool there; only its key and two other tools' "
           "results are used here. " + ", ".join(f"`{n}` {h[:12]}" for n, h in result["files"].items()), "",
           "CALLS edges only, from the files their key covers (`src/requests`, no tests).", "",
           *table.provenance(), "",
           "## 1. Their published figures, recomputed from their raw edges", "",
           table.table(["tool (their version)", "figures", *header], [
               [f"{t} {c['their_version']}", name, *shown(c[name])]
               for t, c in result["tools"].items() for name in ("published", "recomputed")]), "",
           "## 2. The two keys", "",
           table.table(["their SCIP calls", "our pyright calls", "in both", "only theirs", "only ours"],
                       [[result["their_calls"], result["our_calls"], result["both"],
                         len(result["only_theirs"]), len(result["only_ours"])]]), "",
           "Our kind of the edges only we have: " + ", ".join(
               f"{k} {n}" for k, n in sorted(Counter(e[2] for e in result["only_ours"]).items())) + ".", ""]
    path = HERE / "calibration_disagreements.csv"
    if path.exists():
        with open(path, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if [[r["side"], r["from"], r["to"]] for r in rows] != [list(s[:3]) for s in result["sample"]]:
            raise SystemExit(f"{path.name} does not explain the drawn sample")
        counts = Counter((r["side"], r["cause"]) for r in rows)
        out += [f"{len(rows)} disagreements, drawn with a fixed seed and read by Claude "
                f"(`track_a/{path.name}`; not checked by a second person):", "",
                table.table(["side", "cause", "edges"], [[*k, n] for k, n in sorted(counts.items())]), ""]
    out += ["## 3. The two pipelines, on the symbols we asked about", "",
            "Callers and callees of our sampled `requests` symbols, scored against **their** key. "
            "\"Their export\" is their converter's full edge dump at their version; \"our answers\" is "
            "what the tool returned to our queries at the version in `tools.lock.toml`.", "",
            table.table(["tool", "source (version)", *header], [
                row for t, c in result["tools"].items() for row in (
                    [t, f"their export ({c['their_version']})", *shown(c["asked_their_export"])],
                    [t, f"our answers ({lock[t]['version']})", *shown(c["asked_our_answers"])])])]
    return "\n".join(out)


if __name__ == "__main__":
    main()
