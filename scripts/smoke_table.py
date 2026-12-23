"""Turn the stored smoke-test output into a table: which expected callers did each answer name?

    python scripts/smoke_table.py        # writes results/phase0/summary.md

A smoke test on a 10-function fixture, not a score. Callers are compared by function
name only. Normalizations, the same idea for every tool: entries that stand for a
file, module or import statement are not callers; only direct (one hop) callers count.
"""
import json
import re
from pathlib import Path

from smoke import LANGS, QUERIES, REPO, split

RESULTS = REPO / "results/phase0"
FILE_LIKE = re.compile(r"\.(py|ts|java)$")


def tail(name):
    """'shop.discounts.HalfOff.apply(double)' -> 'apply'."""
    return re.split(r"\.|::|/", name.split("(")[0].strip("."))[-1]


def mcp_replies(tool, lang):
    for line in (RESULTS / tool / lang / "raw.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if "call" in record and record["call"]["tool"] != "initial_instructions":
            yield record["reply"]["content"][0]["text"]


def first_json(text):
    return json.JSONDecoder().raw_decode(text[text.index("{"):])[0]


def codegraph(lang):
    text = (RESULTS / "codegraph" / lang / "raw.txt").read_text(encoding="utf-8")
    for block in re.split(r"^\$ ", text, flags=re.M)[1:]:
        answer = first_json(block.split("\n", 1)[1])
        yield [c["name"] for d in answer["definitions"] for c in d["callers"] if not FILE_LIKE.search(c["name"])]


def codebase_memory(lang):
    for text in mcp_replies("codebase-memory-mcp", lang):
        rows = [line.split() for line in text.splitlines() if line.startswith("  ")]
        yield [tail(r[0]) for r in rows if r[1] == "1"]


def gitnexus(lang):
    for text in mcp_replies("gitnexus", lang):
        calls = first_json(text).get("incoming", {}).get("calls", [])
        yield [tail(c["uid"].split(":")[-1].split("#")[0]) for c in calls]


def code_review_graph(lang):
    for text in mcp_replies("code-review-graph", lang):
        yield [r["name"] for r in first_json(text)["results"]]


def serena(lang):
    for text in mcp_replies("serena", lang):
        names = []
        for kinds in first_json(text).values():
            for kind, refs in kinds.items():
                if kind == "File":
                    continue
                for ref in refs:
                    path = ref["name_path"].split("/")
                    # A reference inside a local variable belongs to the enclosing function.
                    names.append(path[-2] if kind in ("Constant", "Variable") and len(path) > 1 else path[-1])
        yield names


def graphify(lang):
    for text in mcp_replies("graphify", lang):
        yield [tail(line.split("<--")[1].split("[")[0].strip()) for line in text.splitlines()
               if "<--" in line and "[calls]" in line]


def codegraphcontext(lang):
    for text in mcp_replies("codegraphcontext", lang):
        yield [r["caller_function"] for r in first_json(text)["results"]["results"]]


def jcodemunch(lang):
    for text in mcp_replies("jcodemunch", lang):
        yield [c["name"] for c in first_json(text)["callers"]]


def repowise(lang):
    for text in mcp_replies("repowise", lang):
        target = next(iter(first_json(text)["targets"].values()))
        yield [c["name"] for c in target.get("callers") or [] if c.get("edge_type") == "calls"]


def optave_codegraph(lang):
    for text, query in zip(mcp_replies("optave-codegraph", lang), QUERIES[lang]):
        results = first_json(text)["results"]
        yield [tail(c["name"]) for r in results if tail(r["name"]) == split(query)[2] for c in r["callers"]]


def prism(lang):
    text = (RESULTS / "prism" / lang / "raw.txt").read_text(encoding="utf-8")
    for block in re.split(r"^\$ ", text, flags=re.M)[1:]:
        yield [tail(m) for m in re.findall(r"^\s+\d\.\d\d\s+\w+\s+(\S+)", block, flags=re.M)]


PARSERS = {
    "codegraph": codegraph, "codebase-memory-mcp": codebase_memory, "gitnexus": gitnexus,
    "code-review-graph": code_review_graph, "serena": serena, "graphify": graphify,
    "codegraphcontext": codegraphcontext, "jcodemunch": jcodemunch, "repowise": repowise,
    "optave-codegraph": optave_codegraph, "prism": prism,
}
NOT_SUPPORTED = {("prism", "typescript")}


def compare(expected, answered):
    missing, extra = sorted(expected - answered), sorted(answered - expected)
    if not missing and not extra:
        return "all"
    parts = [f"missing {', '.join(missing)}"] if missing else []
    parts += [f"extra {', '.join(extra)}"] if extra else []
    return "; ".join(parts)


def main():
    truth = json.loads((REPO / "fixture/expected.json").read_text(encoding="utf-8"))["languages"]
    # Gate: the right answer must read "all", an empty one must not.
    assert compare({"a"}, {"a"}) == "all" and compare({"a"}, set()) == "missing a"
    header = [f"{lang}: {split(q)[2]}" for lang in LANGS for q in QUERIES[lang]]
    rows = []
    for tool, parse in PARSERS.items():
        cells = []
        for lang in LANGS:
            if (tool, lang) in NOT_SUPPORTED:
                cells += ["not supported"] * len(QUERIES[lang])
                continue
            answers = list(parse(lang))
            assert len(answers) == len(QUERIES[lang]), (tool, lang, len(answers))
            for query, answered in zip(QUERIES[lang], answers):
                expected = {tail(c) for c in truth[lang]["answers"][query]["callers"]}
                cells.append(compare(expected, set(answered)))
        rows.append((tool, cells))
    # prism was written by this benchmark's author and ranks below the selection cap (docs/tools.md).
    labels = {"prism": "prism (author's own tool, below the selection cap: extra row)"}
    lines = ["# Fixture smoke test: callers", "",
             "Generated by `python scripts/smoke_table.py` from the raw output in this folder.",
             "`all` = exactly the expected callers were named. Not a score (10-function fixture, names only).", "",
             "| Question | " + " | ".join(labels.get(tool, tool) for tool, _ in rows) + " |",
             "|---" * (len(rows) + 1) + "|"]
    for i, question in enumerate(header):
        lines.append(f"| {question} | " + " | ".join(cells[i] for _, cells in rows) + " |")
    (RESULTS / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
