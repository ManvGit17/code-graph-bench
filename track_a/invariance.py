"""Does an answer follow the code or the name? (plan, section 8). No tool is run here.

    python track_a/invariance.py

For every changed symbol, a tool's callers on the mutant copy are set against its callers on the
untouched repo, and both against the answer key, all mapped through the rename or move.
Scoring rules are score.py's. A question not answered counts as answering nothing.
"""
import json

import score
import table
import truth

MUTANTS = table.RESULTS / "mutants"
OUT = truth.PROJECT / "docs" / "results" / "track-a-python-invariance.md"
MUTATIONS = ("rename-unique", "rename-collision", "move")


def renamer(changes):
    """A function from an untouched node id to its id in the mutant copy. What is nested in a
    renamed or moved function goes with it."""
    def rename(node):
        for change in changes:
            old, new = change["old"], change["new"]
            if node == old or node.startswith(old + "."):
                return new + node[len(old):]
        return node
    return rename


def mapped_key(edges, rename, properties):
    moved = [dict(e, **{"from": rename(e["from"]), "to": rename(e["to"])}) for e in edges]
    return truth.Truth(moved, properties={rename(p) for p in properties})


def scored(row, key):
    """(answer, emitted, right, expected) under one key; unanswered is an empty answer."""
    if row["status"] != "ok":
        row = dict(row, answer=[], unmapped=[])
    answer, expected = score.adjusted(row, key)
    return answer, len(answer) + len(row["unmapped"]), len(answer & expected), len(expected)


def compare(before, after, old_key, new_key, rename):
    """One changed symbol: the untouched answer, carried over, against the mutant's."""
    was, was_emitted, was_right, was_expected = scored(before, old_key)
    now, now_emitted, now_right, now_expected = scored(after, new_key)
    carried = {rename(n) for n in was}
    union = carried | now
    return {"overlap": len(carried & now) / len(union) if union else None,
            "same": carried == now and was_emitted == now_emitted,
            "answered": [before["status"] == "ok", after["status"] == "ok"],
            "before": [was_emitted, was_right, was_expected],
            "after": [now_emitted, now_right, now_expected]}


def total(rows):
    overlaps = [r["overlap"] for r in rows if r["overlap"] is not None]
    result = {"symbols": len(rows), "same": sum(r["same"] for r in rows),
              "overlap": score.mean(overlaps),
              "unanswered": [sum(not r["answered"][i] for r in rows) for i in (0, 1)]}
    for side in ("before", "after"):
        emitted, right, expected = (sum(r[side][i] for r in rows) for i in range(3))
        result[side] = {"emitted": emitted, "right": right, "expected": expected,
                        "precision": round(right / emitted, 4) if emitted else None,
                        "recall": round(right / expected, 4) if expected else None}
    return result


def collect():
    """{(mutation, tool, key): rows}, the records, and the cells that have no results."""
    rows, missing = {}, []
    records = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(MUTANTS.glob("*.json"))]
    for record in records:
        if not record["kept"]:
            continue
        repo, mutation = record["repo"], record["mutation"]
        rename = renamer(record["changes"])
        edges = truth.read_jsonl(truth.DATA / repo / "static.jsonl.gz")
        properties = set(json.loads(truth.PROPERTIES.read_text(encoding="utf-8"))[repo]["properties"])
        _, keys = truth.load(repo)
        # The runtime key is mapped the same way, so Serena has a key that is not its own.
        runtime_edges = truth.read_jsonl(truth.DATA / repo / "runtime.jsonl.gz")
        mapped = {"static": mapped_key(edges, rename, properties),
                  "runtime": mapped_key(runtime_edges, rename, properties)}
        for tool in table.ADAPTERS:
            after_file = table.RESULTS / f"{repo}__{mutation}" / tool / "answers.jsonl"
            before_file = table.RESULTS / repo / tool / "answers.jsonl"
            if not after_file.exists() or not before_file.exists():
                missing.append(f"{repo}/{mutation}/{tool}")
                continue
            before = {r["symbol"]: r for r in truth.read_jsonl(before_file) if r["question"] == "callers"}
            after = {r["symbol"]: r for r in truth.read_jsonl(after_file)}
            for change in record["changes"]:
                if change["old"] not in before or change["new"] not in after:
                    missing.append(f"{repo}/{mutation}/{tool}: {change['old']}")
                    continue
                for key_name in table.keys_for(tool):
                    rows.setdefault((mutation, tool, key_name), []).append(compare(
                        before[change["old"]], after[change["new"]], keys[key_name], mapped[key_name], rename))
    return rows, records, missing


def render(rows, records, missing):
    lines = ["# Track A, Python: invariance", "",
             "Generated by `track_a/invariance.py`; do not edit. Question asked: callers.", "",
             f"**Conflict of interest.** {table.EXTRA_ROW} was written by the author of this benchmark. It is "
             "scored like every other tool.", "",
             *table.provenance(),
             "- Mutant records (SHA-256, first 12): " + ", ".join(
                 f"{p.stem} {table.sha256(p)[:12]}" for p in sorted(MUTANTS.glob("*.json"))), "",
             "## The mutant copies", "",
             table.table(["repo", "mutation", "kept", "symbols", "broke the tests", "tests (untouched)",
                          "tests (mutant)"],
                         [[r["repo"], r["mutation"], "yes" if r["kept"] else f"no: {r['reason']}",
                           len(r.get("changes", [])), len(r["broke_tests"]), tests(r.get("tests_original")),
                           tests(r.get("tests_mutant"))] for r in records]), "",
             "## Results", "",
             "Each tool's answer on the mutant is compared with its answer on the untouched repo, "
             "carried over to the new names. **Same**: identical. **Overlap**: shared over combined, "
             "averaged over symbols where either answer is non-empty. Precision and recall are against "
             "the key mapped the same way, untouched → mutant. Serena is scored against runtime only.", "",
             "After a **move**, the old module imports the function back from where the function "
             "stood, so callers elsewhere still import it from the old place: following it means "
             "following a re-export. The symbol counts are small and no intervals are given.", ""]
    for mutation in MUTATIONS:
        for key_name in truth.KEYS:
            body = []
            for tool in table.ADAPTERS:
                if (mutation, tool, key_name) not in rows:
                    continue
                t = total(rows[mutation, tool, key_name])
                body.append([tool, t["symbols"], f"{t['same']}/{t['symbols']}", table.shown(t["overlap"]),
                             f"{table.shown(t['before']['precision'])} → {table.shown(t['after']['precision'])}",
                             f"{table.shown(t['before']['recall'])} → {table.shown(t['after']['recall'])}",
                             t["after"]["emitted"], f"{t['unanswered'][0]} → {t['unanswered'][1]}"])
            if body:
                lines += [f"### {mutation}, {key_name} key", "",
                          table.table(["tool", "symbols", "same", "overlap", "precision", "recall",
                                       "answers", "unanswered"], body), ""]
    if missing:
        lines += ["## Not run", "", *(f"- {m}" for m in missing), ""]
    return "\n".join(lines)


def tests(counts):
    return f"{counts['passed']} passed, {counts['failed']} failed, {counts['skipped']} skipped" if counts else "n/a"


def main():
    rows, records, missing = collect()
    if not records:
        print("no mutants yet: run track_a\\mutate.ps1 first")
        return
    OUT.write_bytes((render(rows, records, missing) + "\n").encode("utf-8"))
    print(f"wrote {OUT} from {len(records)} mutant records; {len(missing)} cells or symbols not run")


if __name__ == "__main__":
    main()
