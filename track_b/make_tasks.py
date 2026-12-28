"""Draw the Track B tasks and the run order, before any agent is called.

    python track_b/make_tasks.py            (refuses to overwrite; --force redraws)

Writes track_b/tasks.jsonl, track_b/run_order.json and track_b/preregistration.json (SHA-256 of
every file that defines the experiment). After the first call none of them is edited.

Tasks: 15 per question (callers, callees, impact2, tests), 60 in all, about half Python and
half TypeScript. Each asks about one function or method, taken from the static key, that no
Track A query used. Answers must be 1 to 20 items long (impact2 up to 30), so a task can be
finished within 40 tool calls. The answers are not in the task file; the grader reads the key.
"""
import hashlib
import json
import random
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path[:0] = [str(PROJECT / "track_a")]

import truth  # noqa: E402

SEED = 20261221
QUESTIONS = ("callers", "callees", "impact2", "tests")
REPOS = {"python": ("requests", "click", "attrs", "httpx"), "typescript": ("zustand", "h3", "hono")}
PER_QUESTION = {"python": 8, "typescript": 7}  # 32 + 28 = 60 tasks
# Which repository each of a question's tasks comes from. zustand is small (one task per question).
REPO_CYCLE = {"python": ("requests", "click", "attrs", "httpx"),
              "typescript": ("h3", "hono", "zustand", "hono", "h3", "hono", "h3")}
LIMITS = {"callers": (1, 20), "callees": (1, 20), "impact2": (1, 30), "tests": (1, 10)}
CONSTRUCTORS = ("__init__", "constructor")
REPEATS = 3
# The arms, in a fixed list. prism is not in Track B: its MCP server has no graph queries and its
# command line needs Bash, which every arm denies (the user's decision, 2026-12-21).
ARMS = ("baseline", "graphify", "codegraph", "codebase-memory-mcp", "gitnexus",
        "code-review-graph", "serena", "repowise")
LANGUAGES_OF = {}
CORPUS = {"python": {"requests": "requests@611c6162cbc4", "click": "click@656c391b60c9",
                     "attrs": "attrs@89350d09c375", "httpx": "httpx@e347fb5e93b9"},
          "typescript": {"zustand": "zustand@e76346b36c1e", "h3": "h3@238aa8ae9ec5",
                         "hono": "hono@97c6fe1f1229"}}
CORPUS_ROOT = "D:\\cgb-data\\corpus"
REPO_COPIES = "D:\\cgb-data\\track_b\\repos"  # the shared copy every tool indexes and every agent reads

QUESTION_TEXT = {
    "callers": "List every function, method or piece of top-level code that calls `{symbol}` directly. "
               "A call is a call expression; constructing a class counts as a call of it.",
    "callees": "List every function, method or class of this repository that `{symbol}` calls directly. "
               "Leave out library and built-in functions. Constructing a class counts as a call of it.",
    "impact2": "The signature of `{symbol}` is going to change. List the functions that call it directly, "
               "and the functions that call those (two steps out). Leave out top-level code and the function itself.",
    "tests": "List the test files that exercise `{symbol}`: a test in the file calls it, directly or "
             "through other functions. Give file paths, relative to the repository.",
}


def used_by_track_a(language):
    path = PROJECT / "track_a" / "queries" / f"{language}.jsonl"
    return {json.loads(line)["symbol"] for line in path.read_text(encoding="utf-8").splitlines()}


def expected_for(task, key):
    """The key's answer to a task: a set of node ids, or of test files."""
    found = key.answer(task["question"], task["symbol"])
    if task["question"] == "tests":
        return {node.split("::")[0] for node in found}
    return found


def candidates(language, repo, question, taken):
    symbols, keys = truth.load(repo, language=language)
    key = keys["static"]
    low, high = LIMITS[question]
    found = []
    for s in sorted(symbols, key=lambda s: s["id"]):
        path = s["id"].split("::")[0]
        if (s["kind"] not in ("function", "method") or s["id"] in taken
                or truth.is_test_file(path, language) or s["id"].split("::")[1].endswith("<module>")
                or s["id"].rsplit(".", 1)[-1] in CONSTRUCTORS):
            continue
        task = {"question": question, "symbol": s["id"]}
        if low <= len(expected_for(task, key)) <= high:
            found.append(s)
    return found


def draw():
    rng = random.Random(SEED)
    tasks = []
    for language, repos in REPOS.items():
        outside_track_a = used_by_track_a(language)
        for question in QUESTIONS:
            taken = set(outside_track_a)  # a symbol is asked about once per question
            for i in range(PER_QUESTION[language]):
                repo = REPO_CYCLE[language][i % len(REPO_CYCLE[language])]
                pool = [s for s in candidates(language, repo, question, taken)]
                s = rng.choice(pool)
                taken.add(s["id"])
                tasks.append({"task_id": f"{repo}-{question}-{len(tasks) + 1:02d}", "language": language,
                              "repo": repo, "question": question, "symbol": s["id"], "kind": s["kind"],
                              "line": s["line"]})
    for t in tasks:
        symbols, keys = truth.load(t["repo"], language=t["language"])
        t["n_expected"] = len(expected_for(t, keys["static"]))
    return tasks


def choose_pilot(tasks):
    """Nine tasks: for each question the first Python and the first TypeScript task, and one more
    TypeScript callers task. 9 tasks x 8 arms = 72 calls."""
    pilot = []
    for question in QUESTIONS:
        for language in ("python", "typescript"):
            pilot.append(next(t["task_id"] for t in tasks if t["language"] == language and t["question"] == question))
    extra = [t["task_id"] for t in tasks if t["language"] == "typescript" and t["question"] == "callers"][1]
    return pilot + [extra]  # 4 Python and 5 TypeScript tasks


def make_order(tasks, pilot):
    rng = random.Random(SEED + 1)
    groups = [(t, r) for r in range(1, REPEATS + 1) for t in tasks]
    rng.shuffle(groups)
    calls = []
    for t, repeat in groups:
        arms = [a for a in ARMS if t["language"] in LANGUAGES_OF.get(a, (t["language"],))]
        rng.shuffle(arms)
        for arm in arms:
            calls.append({"call_id": f"{t['task_id']}.{arm}.r{repeat}", "task_id": t["task_id"], "arm": arm,
                          "repeat": repeat, "stage": "pilot" if (t["task_id"] in pilot and repeat == 1) else "full"})
    for position, call in enumerate(calls, 1):
        call["position"] = position
    return calls


def main():
    out = HERE / "tasks.jsonl"
    if "--hashes" in sys.argv:
        return write_preregistration()
    if "--amend" in sys.argv:
        return write_preregistration(amendment=sys.argv[sys.argv.index("--amend") + 1])
    if out.exists() and "--force" not in sys.argv:
        sys.exit("tasks.jsonl exists; they are drawn once. --force redraws and discards every stored reply.")
    tasks = draw()
    pilot = choose_pilot(tasks)
    calls = make_order(tasks, pilot)
    out.write_text("".join(json.dumps(t, sort_keys=True) + "\n" for t in tasks), encoding="utf-8", newline="\n")
    (HERE / "run_order.json").write_text(json.dumps({"seed": SEED + 1, "pilot_tasks": pilot, "calls": calls},
                                                    indent=1), encoding="utf-8", newline="\n")
    write_preregistration()
    print(f"{len(tasks)} tasks, {len(calls)} calls in all, pilot {len(pilot)} tasks = "
          f"{sum(c['stage'] == 'pilot' for c in calls)} calls")


def write_preregistration(amendment=None):
    """Hash every file that defines the experiment. Run again (--hashes) only before the first call.
    After the first call a change is made with --amend "reason": the old hash of each changed file
    and the reason are kept in `amendments`, never overwritten."""
    files = ["prompt.md", "tools_rule_baseline.txt", "tools_rule_tool.txt", "tasks.jsonl", "run_order.json",
             "make_tasks.py", "grade.py", "render.py"]
    path = HERE / "preregistration.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    hashes = {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in files}
    amendments = old.get("amendments", [])
    if amendment:
        changed = {n: old["files"][n] for n in files if n in old.get("files", {}) and old["files"][n] != hashes[n]}
        amendments.append({"number": len(amendments) + 1, "date": date.today().isoformat(), "reason": amendment,
                           "hashes_before_the_change": changed})
    path.write_text(json.dumps({"written": "2026-12-21", "before_any_call": True, "seed": SEED, "files": hashes,
                                "amendments": amendments}, indent=1), encoding="utf-8", newline="\n")
    print("wrote preregistration.json" + (f" with amendment {len(amendments)}" if amendment else ""))


if __name__ == "__main__":
    main()
