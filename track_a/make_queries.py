"""Draw the symbols every tool will be asked about, before any tool is asked.

Per repository: 150 symbols outside the test files for Python (75 functions, 60 methods, 15
classes), 100 for TypeScript (50, 40, 10; a repository short of one kind is filled from the
others), a tenth of each with no caller in any key, plus every hand-checked symbol. A class
gets only the callers and impact questions: the keys record no callees or covering tests for
a class.

    python track_a/make_queries.py [python|typescript|java]

Writes track_a/queries/<language>.jsonl and .meta.json. Run once; --force redraws, which
invalidates every stored answer.
"""
import csv
import hashlib
import json
import random
import sys
from pathlib import Path

import truth

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(truth.PROJECT / "truth" / "shared"))

import sample_static  # noqa: E402  (which TypeScript files count as tests when sampling)

SETTINGS = {
    "python": {"seed": 20261219, "quota": {"function": 75, "method": 60, "class": 15},
               "repos": ("requests", "click", "attrs", "httpx")},
    "typescript": {"seed": 20261220, "quota": {"function": 50, "method": 40, "class": 10},
                   "repos": ("zustand", "h3", "hono")},
    # Java has no free functions: 90 methods (constructors included) and 10 classes.
    "java": {"seed": 20261224, "quota": {"method": 90, "class": 10},
             "repos": ("spring-petclinic", "commons-cli", "gson")},
}


def questions_for(kind):
    return ["callers", "impact2"] if kind == "class" else ["callers", "callees", "impact2", "tests"]


def hand_checked(repo, language="python"):
    """The hand-checked symbols whose callers could be listed (all but one of each language)."""
    folder = truth.PROJECT / "truth" / language
    with open(folder / "handcheck.csv", newline="", encoding="utf-8-sig") as f:
        open_ended = {(r["repo"], r["symbol"]) for r in csv.DictReader(f) if r["caller"] == "(open)"}
    with open(folder / "handcheck_symbols.csv", newline="", encoding="utf-8-sig") as f:
        return [r["symbol"] for r in csv.DictReader(f)
                if r["repo"] == repo and (repo, r["symbol"]) not in open_ended]


def in_tests(symbol_id, language):
    if language == "typescript":  # test folders too, as when the hand-check was sampled
        return sample_static.is_test_file(symbol_id)
    if language == "java":
        return truth.is_test_file(symbol_id.split("::")[0], "java")
    return truth.is_test_file(symbol_id.split("::")[0])


def draw(repo, language="python"):
    settings = SETTINGS[language]
    symbols, keys = truth.load(repo, language=language)
    by_id = {s["id"]: s for s in symbols}  # a redefined name (property pair) is one symbol
    pool = sorted(i for i in by_id if not in_tests(i, language))
    if language == "java":  # interfaces and annotation types have no callees, tests or callers
        pool = [i for i in pool if by_id[i]["kind"] in settings["quota"]]
    called = {i for i in pool if any(k.any_into.get(i) for k in keys.values())}
    rng = random.Random(f"{settings['seed']}-{repo}")
    chosen = {}
    for kind, quota in settings["quota"].items():
        of_kind = [i for i in pool if by_id[i]["kind"] == kind]
        quiet = [i for i in of_kind if i not in called]
        busy = [i for i in of_kind if i in called]
        n_quiet = min(len(quiet), round(quota / 10))
        for i in rng.sample(quiet, n_quiet) + rng.sample(busy, min(len(busy), quota - n_quiet)):
            chosen[i] = "random"
    if language in ("typescript", "java"):  # small repositories have few classes
        rest = [i for i in pool if i not in chosen]
        for i in rng.sample(rest, min(len(rest), sum(settings["quota"].values()) - len(chosen))):
            chosen[i] = "random"
    for i in hand_checked(repo, language):
        if language != "java" or i in pool:
            chosen.setdefault(i, "hand-check")
    for i in sorted(chosen):
        s = by_id[i]
        path = i.split("::")[0]
        qualified, name = truth.names_of(i)
        yield {"query_id": f"{repo}-{len(i)}-{hashlib.sha256(i.encode()).hexdigest()[:12]}",
               "repo": repo, "symbol": i, "path": path, "qualname": qualified,
               "name": name, "kind": s["kind"], "line": s["line"],
               "start": s["start"], "end": s["end"], "drawn": chosen[i],
               "questions": questions_for(s["kind"])}


def add_runtime(language):
    """A runtime key was added after the draw. Record its hashes; the queries stay as drawn, and
    the files they were drawn from must be the same."""
    path = HERE / "queries" / f"{language}.meta.json"
    meta = json.loads(path.read_text(encoding="utf-8"))
    for repo, drawn_from in meta["truth_files"].items():
        now = truth.file_hashes(repo, language=language)
        if any(now.get(n) != h for n, h in drawn_from.items() if n.startswith(("static", "symbols", "overrides"))):
            raise SystemExit(f"{repo}: the static key changed since the queries were drawn")
        meta["truth_files"][repo] = now
    path.write_bytes((json.dumps(meta, indent=2, sort_keys=True) + "\n").encode())
    print(f"recorded the runtime files of {', '.join(meta['truth_files'])}")


def main():
    named = [a for a in sys.argv[1:] if not a.startswith("-")]
    language = named[0] if named else "python"
    out = HERE / "queries" / f"{language}.jsonl"
    if "--add-runtime" in sys.argv:
        return add_runtime(language)
    if out.exists() and "--force" not in sys.argv:
        raise SystemExit(f"{out} exists; --force redraws it")
    repos = SETTINGS[language]["repos"]
    rows = [r for repo in repos for r in draw(repo, language)]
    out.parent.mkdir(exist_ok=True)
    out.write_bytes("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode())
    meta = {"seed": SETTINGS[language]["seed"], "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
            "symbols": {repo: sum(r["repo"] == repo for r in rows) for repo in repos},
            "questions": sum(len(r["questions"]) for r in rows),
            "truth_files": {repo: truth.file_hashes(repo, language=language) for repo in repos}}
    out.with_suffix(".meta.json").write_bytes((json.dumps(meta, indent=2, sort_keys=True) + "\n").encode())
    print(json.dumps({k: meta[k] for k in ("symbols", "questions", "sha256")}, indent=2))


if __name__ == "__main__":
    main()
