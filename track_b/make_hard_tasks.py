"""Draw the harder Track B tasks (docs: hard_calls.py registers them and gives each call its prompt).

    python track_b/make_hard_tasks.py      writes track_b/hard_tasks_draft.jsonl

The first pilot's questions were answered by one text search, so every arm scored the same.
A task is hard when text search alone does not settle it:
  - the answer lies in 3 or more files, and
  - a name the agent has to search for (the symbol, or for impact one of its direct callers) is
    defined in 3 or more places, or appears on 5 or more times as many lines as there are answers.
Both are measured on the source and the keys. No tool's output or score is used.

The key has to be trustworthy too. Python: the runtime key adds nothing the static key lacks, and
for the tests question both name the same files. TypeScript has no runtime key yet, so it gets no
tests question. "What does X call" is left out: reading one function answers it.
"""
import json
import os
import random
import re
from collections import Counter
from pathlib import Path

import make_tasks
import truth

HERE = Path(__file__).resolve().parent
OUT = HERE / "hard_tasks_draft.jsonl"
SEED = 20261229
MIN_FILES, SAME_NAME, NOISE = 3, 3, 5
LIMITS = {"callers": (4, 20), "impact2": (6, 30), "tests": (3, 10)}
WANTED = {"httpx": {"callers": 3, "impact2": 3, "tests": 2}, "click": {"callers": 3, "impact2": 2, "tests": 1},
          "h3": {"callers": 3, "impact2": 2}, "hono": {"callers": 3, "impact2": 2}}
# Read by hand and left out: the key cannot be trusted for them. The reason is about the source, not a tool.
REJECTED = {
    "src/context.ts::Context.text": "hono calls handlers and onError through parameters, which the static key "
                                    "cannot see, so the second step out is incomplete",
}
SUFFIXES = {"python": (".py",), "typescript": (".ts", ".tsx", ".mts")}


def name_of(symbol):
    return truth.names_of(symbol)[1]


def lines_with_each_word(language, repo):
    """word -> the number of source lines it appears on: what a text search would return."""
    root = Path(make_tasks.CORPUS_ROOT) / language / make_tasks.CORPUS[language][repo]
    words = Counter()
    for folder, inside, files in os.walk(root):
        inside[:] = [d for d in inside if d not in ("node_modules", ".git")]
        for name in files:
            if name.endswith(SUFFIXES[language]):
                for line in (Path(folder) / name).read_text(encoding="utf-8", errors="replace").splitlines():
                    words.update(set(re.findall(r"[\w$]+", line)))
    return words


def hardness(question, symbol, expected, key, defined, words):
    """What makes this question hard for a text search, or None if it is not."""
    files = {node.split("::")[0] for node in expected}
    if len(files) < MIN_FILES:
        return None
    searched = {symbol}
    if question == "impact2":
        searched |= key.answer("callers", symbol)
    names = {name_of(s) for s in searched if not s.endswith("::<module>")}
    same_name = max(defined[n] for n in names)
    noise = max(words[n] for n in names) / len(expected)
    if same_name < SAME_NAME and noise < NOISE:
        return None
    return {"files": len(files), "same_name": same_name, "lines_per_answer": round(noise, 1)}


def key_is_trusted(task, expected, keys):
    if "runtime" not in keys:
        return task["question"] != "tests"
    ran = make_tasks.expected_for(task, keys["runtime"])
    return ran == expected if task["question"] == "tests" else ran <= expected


def candidates(language, repo, taken):
    symbols, keys = truth.load(repo, language=language)
    words = lines_with_each_word(language, repo)
    defined = Counter(name_of(s["id"]) for s in symbols)
    found = {q: [] for q in WANTED[repo]}
    for s in sorted(symbols, key=lambda s: s["id"]):
        if (s["kind"] not in ("function", "method") or s["id"] in taken
                or truth.is_test_file(s["id"].split("::")[0], language) or name_of(s["id"]) in make_tasks.CONSTRUCTORS):
            continue
        for question in found:
            task = {"language": language, "repo": repo, "question": question, "symbol": s["id"],
                    "kind": s["kind"], "line": s["line"]}
            expected = make_tasks.expected_for(task, keys["static"])
            low, high = LIMITS[question]
            if low <= len(expected) <= high and key_is_trusted(task, expected, keys):
                why = hardness(question, s["id"], expected, keys["static"], defined, words)
                if why:
                    found[question].append({**task, "n_expected": len(expected), "hard": why})
    return found


def draw():
    rng = random.Random(SEED)
    first = {json.loads(line)["symbol"] for line in (OUT.parent / "tasks.jsonl").read_text(encoding="utf-8").splitlines()}
    tasks, pools = [], {}
    for language, repos in make_tasks.CORPUS.items():
        for repo in repos:
            if repo not in WANTED:
                continue
            pool = candidates(language, repo, make_tasks.used_by_track_a(language) | first)
            names = set()  # a name is asked about once per repository
            for question, number in WANTED[repo].items():
                pools[f"{repo} {question}"] = len(pool[question])
                rng.shuffle(pool[question])
                for task in pool[question]:
                    if number and name_of(task["symbol"]) not in names and task["symbol"] not in REJECTED:
                        names.add(name_of(task["symbol"]))
                        number -= 1
                        tasks.append({"task_id": f"hard-{repo}-{question}-{len(tasks) + 1:02d}", **task})
                if number:
                    raise SystemExit(f"{repo} {question}: {number} tasks short")
    return tasks, pools


def main():
    tasks, pools = draw()
    OUT.write_text("".join(json.dumps(t, sort_keys=True) + "\n" for t in tasks), encoding="utf-8", newline="\n")
    print(f"drafted {len(tasks)} tasks; candidates: {pools}")


if __name__ == "__main__":
    main()
