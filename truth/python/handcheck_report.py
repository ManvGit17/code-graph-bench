"""Compare the keys with the hand-check and write every number in docs/truth-<language>.md.

    python truth/python/handcheck_report.py               Python: static and runtime
    python truth/python/handcheck_report.py typescript    TypeScript: static only (Phase 3a)

Input: handcheck_symbols.csv (the 50 symbols, plus the user's re-checks) and handcheck.csv,
one row per true caller: repo,symbol,caller,how,evidence
    how       direct   the source names this symbol at the call
              dispatch the call names something else (a base method, a variable or parameter
                       holding the function, or syntax such as `with` or `<`)
              external library or C code makes the call (map, sorted, a framework)
    evidence  file:line of the call site
A symbol with no callers has one row with caller = (none). A symbol whose callers cannot be
listed by reading (e.g. a stream's `write`, called by C for every print) has one row with
caller = (open); it is left out of the scores and counted.
Output: handcheck_marks.csv (each edge of each key: right, wrong or missing) and the tables.
"""
import csv
import math
import sys
from pathlib import Path

import common

HERE = Path(__file__).resolve().parent
BEGIN, END = "<!-- generated: begin -->", "<!-- generated: end -->"
HOW = ("direct", "dispatch", "external")


def wilson(hits, total, z=1.96):
    """95% confidence interval for a proportion; behaves well for small samples."""
    if not total:
        return "n/a"
    p = hits / total
    centre = p + z * z / (2 * total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    low, high = (centre - spread) / (1 + z * z / total), (centre + spread) / (1 + z * z / total)
    return f"{p:.2f} [{max(0, low):.2f}, {min(1, high):.2f}] ({hits}/{total})"


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def table(header, rows):
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(c) for c in line) + " |" for line in lines)


def run_tables():
    rows, diffs = [], []
    for name in common.load_corpus():
        folder = common.TRUTH_DIR / name
        try:
            static = common.json.loads((folder / "meta_static.json").read_text(encoding="utf-8"))
            runtime = common.json.loads((folder / "meta_runtime.json").read_text(encoding="utf-8"))
            tests = common.json.loads((folder / "pytest-summary.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            rows.append([name] + ["not run"] * 6)
            continue
        c = static["counts"]
        rows.append([name, c["symbols"], c["edges"], runtime["counts"]["edges"],
                     "/".join(str(tests["untraced"][k]) for k in ("passed", "failed", "skipped")),
                     "/".join(str(tests["traced"][k]) for k in ("passed", "failed", "skipped")),
                     len(tests["differences"])])
        diffs += [f"- {name}: `{test}` untraced {a}, traced {b}"
                  for test, (a, b) in tests["differences"].items()]
    out = table(["repo", "symbols", "static edges", "runtime edges",
                 "untraced pass/fail/skip", "traced pass/fail/skip", "tests that differ"], rows)
    return out + ("\n\nTests with a different outcome under the tracer:\n\n" + "\n".join(diffs)
                  if diffs else "")


def handcheck_tables(folder=HERE, truth_dir=common.TRUTH_DIR, keys=("static", "runtime")):
    symbols_file, truth_file = folder / "handcheck_symbols.csv", folder / "handcheck.csv"
    if not (symbols_file.exists() and truth_file.exists()):
        return "Hand-check: not done yet."
    symbols = read_csv(symbols_file)
    truth, open_ended = {}, set()
    for row in read_csv(truth_file):
        key = (row["repo"], row["symbol"])
        callers = truth.setdefault(key, {})
        if row["caller"] == "(open)":
            open_ended.add(key)
        elif row["caller"] != "(none)":
            if row["how"] not in HOW or not row["evidence"]:
                raise SystemExit(f"bad row (how must be one of {HOW}, evidence required): {row}")
            callers[row["caller"]] = row["how"]
    unchecked = [s["symbol"] for s in symbols if (s["repo"], s["symbol"]) not in truth]
    if unchecked:
        raise SystemExit(f"{len(unchecked)} sampled symbols have no rows in handcheck.csv: {unchecked[:3]}")

    scored = [s for s in symbols if (s["repo"], s["symbol"]) not in open_ended]
    marks, scores = [], []
    for key_name in keys:
        edges = {name: common.read_jsonl(truth_dir / name / f"{key_name}.jsonl")
                 for name in {s["repo"] for s in symbols}}
        right = emitted = found = expected = found_direct = direct = 0
        recalls = []  # one per symbol, so a symbol with 250 callers counts once
        for s in scored:
            said = {e["from"] for e in edges[s["repo"]] if e["to"] == s["symbol"]}
            true = truth[(s["repo"], s["symbol"])]
            for caller in sorted(said | set(true)):
                verdict = ("right" if caller in said and caller in true
                           else "wrong" if caller in said else "missing")
                marks.append([key_name, s["repo"], s["symbol"], caller, verdict])
            right += len(said & set(true))
            emitted += len(said)
            found += len(said & set(true))
            if true:
                recalls.append(len(said & set(true)) / len(true))
            expected += len(true)
            direct += sum(how == "direct" for how in true.values())
            found_direct += sum(c in said for c, how in true.items() if how == "direct")
        scores.append([key_name, emitted, wilson(right, emitted), wilson(found, expected),
                       wilson(found_direct, direct),
                       f"{sum(recalls) / len(recalls):.2f} ({len(recalls)} symbols)"])
    with open(folder / "handcheck_marks.csv", "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["key", "repo", "symbol", "caller", "verdict"])
        out.writerows(marks)

    answered = [s for s in symbols if s["user_check"] == "yes" and s["user_agrees"] in ("yes", "no")]
    agreed = sum(s["user_agrees"] == "yes" for s in answered)
    wanted = sum(s["user_check"] == "yes" for s in symbols)
    return "\n\n".join([
        f"Hand-check of {len(scored)} symbols (their callers), with 95% Wilson intervals. "
        f"{len(open_ended)} of the {len(symbols)} sampled are left out because their callers cannot "
        "be listed by reading the source. Intervals treat edges as independent, so they are "
        "narrower than they should be when a few symbols have many callers.",
        table(["key", "edges emitted", "precision", "recall (all true callers)",
               "recall (direct calls only)", "recall, mean per symbol"], scores),
        f"User re-check: {len(answered)} of {wanted} done; agreed on {wilson(agreed, len(answered))}.",
    ])


def static_tables(language):
    """The key sizes of a language that has no runtime truth yet."""
    rows = []
    for name in common.pipeline.load_corpus(language):
        meta = common.json.loads((common.DATA / "truth" / language / name / "meta_static.json")
                                 .read_text(encoding="utf-8"))
        rows.append([name, meta["commit"][:12], meta["counts"]["symbols"], meta["counts"]["edges"],
                     meta["files_sha256"][:12]])
    return table(["repo", "commit", "symbols", "static edges", "source hash"], rows)


def main():
    language = sys.argv[1] if len(sys.argv) > 1 else "python"
    doc = common.PROJECT / "docs" / f"truth-{language}.md"
    if language == "python":
        body = f"{run_tables()}\n\n{handcheck_tables()}"
    else:
        folder, truth_dir = HERE.parent / language, common.DATA / "truth" / language
        body = f"{static_tables(language)}\n\n{handcheck_tables(folder, truth_dir, ('static',))}"
    text = doc.read_text(encoding="utf-8")
    head, _, rest = text.partition(BEGIN)
    _, _, tail = rest.partition(END)
    if not tail and END not in text:
        raise SystemExit(f"{doc} has no generated block")
    doc.write_text(f"{head}{BEGIN}\n{body}\n{END}{tail}", encoding="utf-8", newline="\n")
    print(body)


if __name__ == "__main__":
    main()
