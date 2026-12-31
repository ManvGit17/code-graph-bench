"""Write the Track A results from the stored answers: `make track-a LANG=python`
(or typescript, or java).

Reads results/track_a/<language>/<repo>/<tool>/answers.jsonl, writes
results/track_a/<language>/scores.json and docs/results/track-a-<language>.md. No tool is run
and nothing depends on the clock, so a second run gives the same bytes.
"""
import hashlib
import json
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "adapters")]

import score  # noqa: E402
import truth  # noqa: E402
from registry import ADAPTERS, EXTRA_ROW  # noqa: E402

REPOS_OF = {"python": ("requests", "click", "attrs", "httpx"), "typescript": ("zustand", "h3", "hono"),
            "java": ("spring-petclinic", "commons-cli", "gson")}
TITLES = {"python": "Python", "typescript": "TypeScript", "java": "Java"}
KEY_LINES = {
    "typescript": "- Keys: static (TypeScript's language server) and runtime (the repositories' own tests, recorded): `docs/truth-typescript.md`",
    "java": "- Keys: static (Eclipse JDT LS) and runtime (the repositories' own tests under a tracer): `docs/truth-java.md`"}


def use_language(language):
    """Which language the functions below read and write. Python until told otherwise."""
    global LANGUAGE, RESULTS, DOC, QUERIES, REPOS
    LANGUAGE = language
    RESULTS = truth.PROJECT / "results" / "track_a" / language
    DOC = truth.PROJECT / "docs" / "results" / f"track-a-{language}.md"
    QUERIES = HERE / "queries" / f"{language}.jsonl"
    REPOS = REPOS_OF[language]


use_language("python")
EXTRA_LABEL = f"{EXTRA_ROW} (author's own, extra row)"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def keys_for(tool):
    """Serena is LSP-backed: circular against a static key made with a language server."""
    keys = truth.KEYS_OF[LANGUAGE]
    return tuple(k for k in keys if k != "static") if tool == "serena" else keys


def load_cells(query_hash):
    cells, stopped = {}, {}
    for tool, cls in ADAPTERS.items():
        for repo in REPOS:
            if not cls.supports_in(LANGUAGE):
                continue  # nothing was asked
            folder = RESULTS / repo / tool
            if not (folder / "answers.jsonl").exists():
                continue
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            if meta["queries_sha256"] != query_hash:
                raise SystemExit(f"{folder} answered a different query file; run it again")
            cells[repo, tool] = truth.read_jsonl(folder / "answers.jsonl")
            if "stopped" in meta:
                stopped[f"{repo}/{tool}"] = meta["stopped"]
    return cells, stopped


def table(header, rows):
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(c) for c in line) + " |" for line in lines)


def shown(value, ci=None):
    if value is None:
        return "n/a"
    return f"{value:.2f} [{ci[0]:.2f}, {ci[1]:.2f}]" if ci else f"{value:.2f}"


def label(tool):
    return EXTRA_LABEL if tool == EXTRA_ROW else tool


def build(cells, keys, stopped):
    """scores.json: one entry per tool, question, key and repository (and "all")."""
    flags = {f"{repo}/{tool}": reason for (repo, tool), records in cells.items()
             if (reason := score.flag_reason(records, keys))}
    for cell, why in stopped.items():
        flags[cell] = f"stopped early ({why}); {flags.get(cell, 'not all questions were asked')}"
    scores, other = [], []
    for tool, cls in ADAPTERS.items():
        good = [r for r in REPOS if (r, tool) in cells and f"{r}/{tool}" not in flags]
        for question in score.QUESTIONS:
            if question not in cls.supports_in(LANGUAGE):
                continue
            for key in keys_for(tool):
                for repo in [*good, "all"]:
                    records = [x for r in (good if repo == "all" else [repo])
                               for x in cells[r, tool] if x["question"] == question]
                    if records:
                        cell = score.summarize(records, keys, key, f"{tool}/{question}/{key}/{repo}")
                        scores.append({"tool": tool, "question": question, "key": key, "repo": repo,
                                       "repos": len(good) if repo == "all" else 1, **cell})
                if question in ("callers", "callees"):
                    records = [x for r in good for x in cells[r, tool]]
                    for kind in truth.KINDS_OF[LANGUAGE][1:]:
                        found, expected = score.other_kind_recall(records, keys, key, kind, question)
                        other.append({"tool": tool, "question": question, "key": key, "kind": kind,
                                      "found": found, "expected": expected})
    return {"flags": flags, "scores": scores, "other_kinds": other}


TEST_NOTES = {"python": ("**Read before comparing tools.** The key counts every test that reaches X, directly or not. "
             "code-review-graph and " + EXTRA_ROW + " are asked through a tests query that returns direct "
             "test callers only, so their recall is low by design of that query. The others are asked "
             "for transitive callers (depth 10 to 32) and filtered to test functions."),
    "typescript": (
        "**Read before comparing tools.** TypeScript tests are scored by test file (`.test.` or `.spec.` in "
        "the name): the key lists the test files that reach X through calls, and an answer is reduced to "
        "its test files. The runtime key lists the test files during which X ran. Python's figures count functions, so the two are not comparable. Most tests are "
        "unnamed callbacks, so a tool can only say which file. CodeGraph's test-file entries are kept for this "
        "question, though its reply cannot tell a call from an import, which costs it precision. "
        "code-review-graph's query returns direct tests only."),
    "java": (
        "**Read before comparing tools.** Java tests are scored by test method: a method marked `@Test` (or "
        "another JUnit test annotation, or a JUnit 3 `testX()`), as Python counts test functions. "
        "code-review-graph's and " + EXTRA_ROW + "'s tests queries return direct test callers only.")}


def coverage_note(flags):
    """Pooled figures leave flagged cells out, so tools may cover different repositories."""
    if not flags:
        return []
    return ["## Not every pooled figure covers the same repositories", "",
            *[f"- **{label(tool)}** is pooled without {repo}: {reason}." for cell, reason in flags.items()
              for repo, tool in [cell.split("/")]], ""]


def render(result, cells, header, outside=None):
    out = [*header, *coverage_note(result["flags"])]
    titles = {"callers": "Callers of X", "callees": "Callees of X",
              "impact2": "Impact of X to depth 2", "tests": "Tests covering X"}
    for question, title in titles.items():
        for key in truth.KEYS_OF[LANGUAGE]:
            rows = []
            for tool, cls in ADAPTERS.items():
                if key not in keys_for(tool):
                    why = "not scored: LSP-backed" + ("; needs runtime truth (Phase 3b)" if "runtime" not in truth.KEYS_OF[LANGUAGE] else "")
                    rows.append([label(tool)] + [why] + [""] * 8)
                    continue
                if question not in cls.supports_in(LANGUAGE):
                    rows.append([label(tool)] + ["not supported"] + [""] * 8)
                    continue
                found = [s for s in result["scores"] if (s["tool"], s["question"], s["key"], s["repo"])
                         == (tool, question, key, "all")]
                if not found:
                    rows.append([label(tool)] + ["not run or flagged"] + [""] * 8)
                    continue
                s = found[0]
                rows.append([label(tool), shown(s["precision"], s["precision_ci"]),
                             shown(s["recall"], s["recall_ci"]), s["emitted"], shown(s["recall_all_asked"]),
                             f"{shown(s['precision_mean'])} / {shown(s['recall_mean'])}",
                             f"{s['not_found']} / {s['error']}",
                             f"{s['quiet_when_nothing'][0]}/{s['quiet_when_nothing'][1]}",
                             f"{s['right']}/{s['expected']}", s["repos"]])
            out += [f"## {title}: {key} truth", "", *([TEST_NOTES[LANGUAGE], ""] if question == "tests" else []), table(
                ["tool", "precision [95%]", "recall [95%]", "answers emitted", "recall, all asked",
                 "mean P / R per symbol", "not found / error", "quiet when nothing", "right / expected",
                 "repos"], rows), ""]
    per_repo = [[label(s["tool"]), s["repo"], s["question"], s["key"], shown(s["precision"]),
                 shown(s["recall"]), s["emitted"]]
                for s in result["scores"] if s["repo"] != "all"]
    out += ["## Per repository", "", table(
        ["tool", "repo", "question", "key", "precision", "recall", "answers emitted"], per_repo), ""]
    rows = [[label(o["tool"]), o["question"], o["key"], o["kind"], f"{o['found']}/{o['expected']}"]
            for o in result["other_kinds"] if o["expected"]]
    out += ["## Edges outside the headline: recall only", "",
            table(["tool", "question", "key", "edge kind", "found / expected"], rows), ""]
    if outside:
        out += ["## Answers set aside", "", "Entries in JavaScript files (the key does not read them), and "
                "callees that are finer than the key's symbols. Neither right nor wrong.", "",
                table(["tool", "answers set aside"], [[label(t), n] for t, n in outside.items()]), ""]
    missing = [f"{repo}/{tool}" for tool, cls in ADAPTERS.items() if cls.supports_in(LANGUAGE)
               for repo in REPOS if (repo, tool) not in cells]
    out += ["## Cells not scored", ""]
    out += [f"- {cell}: flagged, {reason}" for cell, reason in result["flags"].items()]
    out += [f"- {cell}: not run" for cell in missing]
    if not result["flags"] and not missing:
        out.append("None.")
    return "\n".join(out) + "\n"


def query_hash():
    return sha256(QUERIES)


def provenance():
    """What a results file was made from."""
    lock = tomllib.loads((truth.PROJECT / "tools.lock.toml").read_text(encoding="utf-8"))["tools"]
    with open(truth.PROJECT / "corpus" / f"{LANGUAGE}.toml", "rb") as f:
        commits = {r["name"]: r["commit"][:12] for r in tomllib.load(f)["repo"]}
    return ["- Tool versions: " + ", ".join(f"{t} {lock[t]['version']}" for t in ADAPTERS),
            "- Corpus commits: " + ", ".join(f"{r} {c}" for r, c in commits.items()),
            f"- Query file SHA-256: `{query_hash()}`"]


TYPESCRIPT_READING = [
    "- **The static key is incomplete**, so its precision is a lower bound: a call it cannot see (a hook handed "
    "back by a factory, a call through a parameter) makes a correct tool answer count as wrong. On the "
    "hand-checked symbols the key found 137 of 145 true callers (`docs/truth-typescript.md`).",
    "- An implementation of an expected method is neither right nor wrong, and neither is an answer the "
    "key gives for the method an implementation overrides.",
    "- **The runtime key knows only what the tests ran.** A correct answer about a call no test makes counts "
    "as wrong, so its precision is a lower bound too. It has the calls through parameters and factories that "
    "the static key misses (`docs/results/typescript-keys.md`). It names the method that ran, and does not "
    "judge a symbol with no body, such as an interface method.",
    "- A tool's node finer than the key's symbols is read as the function that holds its line; as a callee "
    "it is set aside. Answers in JavaScript files are set aside.",
    "- Tools read each repository without `node_modules`. prism does not support TypeScript. Serena is "
    "never scored against the static key: it uses the same language server. It lists references, not "
    "calls, so passing a function as a value counts; imports, re-exports and comments are left out."]


JAVA_READING = [
    "- Ids carry the parameter types (`Gson.toJson(Object)`), so overloads are separate symbols. A tool's "
    "answer is matched to an overload by the signature or line it gives; one it gives by name only counts "
    "as any overload of that name, once (`docs/truth-java.md`).",
    "- An implementation of an expected method is neither right nor wrong, and neither is an answer the "
    "key gives for the method an implementation overrides. A method reference (`Lib::over`) is scored apart.",
    "- Lambdas, anonymous and local classes fold into the method around them. An answer naming a method "
    "Java writes itself (a record accessor, an enum's `values()`) is set aside.",
    "- **The runtime key knows only what the tests ran.** A correct answer about a call no test makes counts "
    "as wrong, so its precision is a lower bound. It names the override that ran: naming the parent's method "
    "is neither right nor wrong. It does not judge a method with no body.",
    "- Tools read each repository (gson: its `gson/` module) without build output. Serena is never scored "
    "against the static key, which is made with the same kind of language server. It lists references, not "
    "calls; imports and mentions in comments are left out."]
READING = {"typescript": TYPESCRIPT_READING, "java": JAVA_READING}


def header_lines(cells, query_meta):
    lock = tomllib.loads((truth.PROJECT / "tools.lock.toml").read_text(encoding="utf-8"))["tools"]
    with open(truth.PROJECT / "corpus" / f"{LANGUAGE}.toml", "rb") as f:
        commits = {r["name"]: r["commit"][:12] for r in tomllib.load(f)["repo"]}
    adapters = {p.name: sha256(p)[:12] for p in sorted((truth.PROJECT / "adapters").glob("*.py"))
                if not p.name.startswith("test_")}
    hashes = {repo: {n.split(".")[0]: h[:12] for n, h in files.items()}
              for repo, files in query_meta["truth_files"].items()}
    return [
        f"# Track A results: {TITLES[LANGUAGE]}", "",
        f"Generated by `make track-a LANG={LANGUAGE}` from the stored answers. Do not edit.", "",
        f"**Conflict of interest.** {EXTRA_ROW} was written by the author of this benchmark. It is an "
        "extra row below the selection cap, asked and scored like the others.", "",
        "- Tool versions: " + ", ".join(f"{t} {lock[t]['version']}" for t in ADAPTERS),
        "- Corpus commits: " + ", ".join(f"{r} {c}" for r, c in commits.items()),
        f"- Query file SHA-256: `{query_meta['sha256']}` ({query_meta['questions']} questions)",
        *([f"- Property list SHA-256: `{sha256(truth.PROPERTIES)[:12]}`"] if LANGUAGE == "python" else
          [KEY_LINES[LANGUAGE]]),
        "- Truth files (SHA-256, first 12): " + "; ".join(
            f"{r}: " + ", ".join(f"{n} {h}" for n, h in files.items()) for r, files in hashes.items()),
        "- Adapter files (SHA-256, first 12): " + ", ".join(f"{n} {h}" for n, h in adapters.items()),
        "", "## How to read this", "",
        "- Headline edges are plain calls and constructor calls. An answer the key lists as a "
        "decorator, module-level, via-external or property-read edge is left out, neither right "
        "nor wrong.",
        "- Precision and recall pool all answers. Intervals are bootstrap over symbols.",
        "- not_found and error are left out of precision and recall; \"recall, all asked\" counts "
        "them as empty answers.",
        "- An answer that maps to no symbol of the repository is wrong. Library calls are left out.",
        "- A class is asked for callers and impact only."] + READING.get(LANGUAGE, []) + [""]


def main():
    language = sys.argv[1] if len(sys.argv) > 1 else "python"
    if language not in REPOS_OF:
        raise SystemExit(f"unknown language {language!r}: choose from {list(REPOS_OF)}")
    use_language(language)
    query_meta = json.loads(QUERIES.with_suffix(".meta.json").read_text(encoding="utf-8"))
    if sha256(QUERIES) != query_meta["sha256"]:
        raise SystemExit("the query file no longer matches its recorded hash")
    cells, stopped = load_cells(query_meta["sha256"])
    if not cells:
        raise SystemExit(f"no answers under {RESULTS}: run track_a\\run.ps1 first")
    keys = {}
    for repo in sorted({r for r, _ in cells}):
        if truth.file_hashes(repo, language=language) != query_meta["truth_files"][repo]:
            raise SystemExit(f"the truth files of {repo} changed since the queries were drawn")
        keys[repo] = truth.load(repo, language=language, typescript_runtime=True)[1]
    result = build(cells, keys, stopped)
    result["queries_sha256"] = query_meta["sha256"]
    (RESULTS / "scores.json").write_bytes((json.dumps(result, indent=1, sort_keys=True) + "\n").encode())
    DOC.parent.mkdir(parents=True, exist_ok=True)
    outside = {tool: sum(len(r.get("outside", ())) for (repo, name), rows in cells.items() if name == tool
                         for r in rows) for tool in ADAPTERS} if language != "python" else None
    outside = {t: n for t, n in outside.items() if n} if outside else None
    DOC.write_bytes(render(result, cells, header_lines(cells, query_meta), outside).encode())
    print(f"wrote {DOC} from {len(cells)} cells; flagged: {len(result['flags'])}")


if __name__ == "__main__":
    main()
