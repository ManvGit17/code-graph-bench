"""Does an answer follow the code or the name? (plan, section 8). No tool is run here.

    python track_a/invariance.py [python|typescript|java]

For every changed symbol, a tool's callers on the mutant copy are set against its callers on the
untouched repo, and both against the answer key, all mapped through the rename or move.
Scoring rules are score.py's. A question not answered counts as answering nothing.
"""
import json
import sys

import score
import table
import truth

MUTATIONS = ("rename-unique", "rename-collision", "move")
AFTER_A_MOVE = {
    "python": "After a **move**, the old module imports the function back from where the function "
              "stood, so callers elsewhere still import it from the old place: following it means "
              "following a re-export. The symbol counts are small and no intervals are given.",
    "typescript": "After a **move**, the old file re-exports the function from its new file, so callers elsewhere "
                  "still import it from the old place: following it means following a re-export. The symbol counts "
                  "are small and no intervals are given.",
    "java": "After a **move**, a class is in a new package and the imports of its users are changed: following it "
            "means reading the new imports. There is no re-export in Java, so this is not the same test as in the "
            "other languages. One method is asked about per moved class. The symbol counts are small and no "
            "intervals are given."}
# How the copies were made and checked, where it differs from Python (docs/plans/phase-3b-part6.md).
ABOUT = {
    "python": [],
    "typescript": [
        "The TypeScript language server made the renames. A copy must give the same test counts and the same number "
        "of type errors as the untouched one. Only symbols in files the project's own compiler settings read were "
        "used. A symbol can be in more than one of the three copies; in Python it cannot.", ""],
    "java": [
        "Eclipse JDT LS made the renames and the moves. A copy must compile and give the same test counts as the "
        "untouched one. A symbol can be in more than one of the three copies; in Python it cannot.", "",
        "Serena's Java answers on commons-cli are already wrong before any change "
        "([why](track-a-serena.md)), so its Java rows say little.", ""]}


def use_language(language):
    global MUTANTS, OUT
    table.use_language(language)
    MUTANTS = table.RESULTS / "mutants"
    OUT = truth.PROJECT / "docs" / "results" / f"track-a-{language}-invariance.md"


use_language("python")


def renamer(changes):
    """A function from an untouched node id to its id in the mutant copy. What is nested in a
    renamed or moved function goes with it, and so does all of a moved Java file."""
    def rename(node):
        for change in changes:
            if "file" in change:
                if node.split("::")[0] == change["file"][0]:
                    return change["file"][1] + node[len(change["file"][0]):]
                continue
            old, new = change["old"], change["new"]
            if node == old or node.startswith(old + "."):
                return new + node[len(old):]
        return node
    return rename


def carried(edges, rename):
    return [dict(e, **{"from": rename(e["from"]), "to": rename(e["to"])}) for e in edges]


def mapped_key(edges, rename, properties):
    return truth.Truth(carried(edges, rename), properties={rename(p) for p in properties})


def mapped_keys(repo, rename):
    """{key name: the untouched repo's key, carried over to the new names}."""
    folder = truth.data_dir(table.LANGUAGE) / repo
    # The runtime key is mapped the same way, so Serena has a key that is not its own.
    edges = {name: truth.read_jsonl(folder / f"{name}.jsonl.gz") for name in truth.KEYS}
    if table.LANGUAGE == "python":
        properties = set(json.loads(truth.PROPERTIES.read_text(encoding="utf-8"))[repo]["properties"])
        return {name: mapped_key(rows, rename, properties) for name, rows in edges.items()}
    old = truth.load(repo, language=table.LANGUAGE, typescript_runtime=True)[1]
    overrides = [{side: rename(row[side]) for side in ("declared", "implementation")}
                 for row in truth.read_jsonl(folder / "overrides.jsonl.gz")]
    return {name: truth.Truth(
        carried(rows, rename), language=table.LANGUAGE, overrides=overrides,
        test_methods={rename(t) for t in old[name].test_methods},
        no_body={rename(n) for n in old[name].no_body} if old[name].names_what_ran else None)
        for name, rows in edges.items()}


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
    moved = {rename(n) for n in was}
    union = moved | now
    return {"overlap": len(moved & now) / len(union) if union else None,
            "same": moved == now and was_emitted == now_emitted,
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
        _, keys = truth.load(repo, language=table.LANGUAGE, typescript_runtime=True)
        mapped = mapped_keys(repo, rename)
        for tool, cls in table.ADAPTERS.items():
            if not cls.supports_in(table.LANGUAGE):
                continue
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
                    if change["old"] in keys[key_name].no_body:
                        continue  # nothing of it can run: the runtime key does not judge it
                    rows.setdefault((mutation, tool, key_name), []).append(compare(
                        before[change["old"]], after[change["new"]], keys[key_name], mapped[key_name], rename))
    return rows, records, missing


def render(rows, records, missing):
    lines = [f"# Track A, {table.TITLES[table.LANGUAGE]}: invariance", "",
             "Generated by `track_a/invariance.py`; do not edit. Question asked: callers.", "",
             f"**Conflict of interest.** {table.EXTRA_ROW} was written by the author of this benchmark. It is "
             "scored like every other tool.", "",
             *table.provenance(),
             "- Mutant records (SHA-256, first 12): " + ", ".join(
                 f"{p.stem} {table.sha256(p)[:12]}" for p in sorted(MUTANTS.glob("*.json"))), "",
             "## The mutant copies", "", *ABOUT[table.LANGUAGE],
             table.table(["repo", "mutation", "kept", "symbols", "broke the tests", "tests (untouched)",
                          "tests (mutant)"],
                         [[r["repo"], r["mutation"], "yes" if r["kept"] else f"no: {r['reason']}",
                           len(r.get("changes", [])), len(r["broke_tests"]), tests(r.get("tests_original")),
                           tests(r.get("tests_mutant"))] for r in records]), "",
             *checked_keys(records), "## Results", "",
             "Each tool's answer on the mutant is compared with its answer on the untouched repo, "
             "carried over to the new names. **Same**: identical. **Overlap**: shared over combined, "
             "averaged over symbols where either answer is non-empty. Precision and recall are against "
             "the key mapped the same way, untouched → mutant. Serena is scored against runtime only.", "",
             AFTER_A_MOVE[table.LANGUAGE], ""]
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


def checked_keys(records):
    """Which copies had their static key extracted again (mutate_lines.py check), and what differed."""
    rows = [(f"{r['repo']} {r['mutation']}", r["key_check"]) for r in records if "key_check" in r]
    if not rows:
        return []
    differ = [f"{name} ({len(c['only_mapped'])} only in the carried-over key, {len(c['only_extracted_again'])} only "
              "in the new one)" for name, c in rows if c["only_mapped"] or c["only_extracted_again"]]
    unchecked = [f"{r['repo']} {r['mutation']}" for r in records if r["kept"] and "key_check" not in r]
    return ["The key is the untouched repo's, carried over to the new names. As a check it was extracted again from "
            f"{len(rows)} copies: {len(rows) - len(differ)} gave exactly the same calls."
            + (f" Different: {'; '.join(differ)}." if differ else "")
            + (f" Not checked: {', '.join(unchecked)}." if unchecked else ""), ""]


def tests(counts):
    if not counts:
        return "n/a"
    types = f", {counts['type_errors']} type errors" if "type_errors" in counts else ""
    return f"{counts['passed']} passed, {counts['failed']} failed, {counts['skipped']} skipped{types}"


def main():
    use_language(sys.argv[1] if len(sys.argv) > 1 else "python")
    rows, records, missing = collect()
    if not records:
        print("no mutants yet: run track_a\\mutate.ps1 first")
        return
    OUT.write_bytes((render(rows, records, missing) + "\n").encode("utf-8"))
    print(f"wrote {OUT} from {len(records)} mutant records; {len(missing)} cells or symbols not run")


if __name__ == "__main__":
    main()
