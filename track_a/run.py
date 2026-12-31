"""Index a repository with each tool and ask it every question (Phase 2 plan, sections 4, 10).

    python track_a/run.py --repo requests --tool all            a heavy step, started by the user
    python track_a/run.py --repo requests --tool all --rerun    a second run, kept apart
    python track_a/run.py --repo requests --tool all --reparse  re-read stored raw output only
    python track_a/run.py --repo fixture --tool all             a smoke test on fixture/python
    python track_a/run.py --repo requests --tool all --mutants  the mutant copies (mutate.py, mutate_lines.py)
    python track_a/run.py --lang typescript --repo zustand --tool all
    python track_a/run.py --lang java --repo commons-cli --tool all

One tool on one repository at a time. Raw output is saved before it is parsed. A question that
already has raw output is not asked again, so a stopped run continues; --force starts over.
"""
import argparse
import gzip
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "adapters"), str(HERE.parent / "truth" / "python"),
                str(HERE.parent / "truth" / "typescript"), str(HERE.parent / "truth" / "java")]

import common  # noqa: E402  (truth/python: memory meter, corpus, process list)
import pipeline  # noqa: E402  (truth/shared, on the path through common)
import ts_static  # noqa: E402  (truth/typescript: the TypeScript symbol lister)
import java_static  # noqa: E402  (truth/java: the Java symbol lister)

import base  # noqa: E402
import mapping  # noqa: E402
import truth  # noqa: E402
from registry import ADAPTERS  # noqa: E402

WORK = base.CGB / "work" / "track_a"
FIXTURE = "fixture"


def use_language(language):
    """Where this run's questions come from and its answers go."""
    global LANGUAGE, RESULTS, QUERIES, PUBLISHED
    LANGUAGE = language
    RESULTS = base.CGB / "track_a" / language
    QUERIES = HERE / "queries" / f"{language}.jsonl"
    PUBLISHED = base.PROJECT / "results" / "track_a" / language


use_language("python")
PUBLISH_LIMIT = 50 * 2**20  # raw output goes into the project only while the total stays under this


def folder(repo, tool, args):
    return RESULTS.parent / (f"{LANGUAGE}-rerun" if args.rerun else LANGUAGE) / repo / tool


def mutant_record(repo):
    """The record of a mutant copy, named `<repo>__<mutation>` (mutate.py)."""
    name, mutation = repo.split("__")
    return PUBLISHED / "mutants" / f"{name}-{mutation}.json"


def queries_file(repo):
    return mutant_record(repo) if "__" in repo else QUERIES


def queries_hash(repo):
    """The fixture's questions are listed here, not drawn into a file: no hash."""
    file = queries_file(repo)
    return None if repo == FIXTURE else hashlib.sha256(file.read_bytes()).hexdigest()


def restart_if_changed(repo, out):
    """The questions about a mutant are numbered, so a copy that was made again reuses the numbers
    of the old one: its old answers must go."""
    asked = hashlib.sha256(json.dumps(queries_for(repo), sort_keys=True).encode()).hexdigest()
    note = out / "asked.txt"
    if note.exists() and note.read_text(encoding="utf-8") != asked:
        print("  the mutant has changed: starting over")
        remove(out)
    out.mkdir(parents=True, exist_ok=True)
    note.write_text(asked, encoding="utf-8")


def queries_for(repo):
    if "__" in repo:
        return json.loads(mutant_record(repo).read_text(encoding="utf-8"))["queries"]
    if repo != FIXTURE:
        return [q for q in truth.read_jsonl(QUERIES) if q["repo"] == repo]
    rows = []
    for name, symbols in symbols_by_file(base.PROJECT / "fixture" / LANGUAGE).items():
        for s in symbols:
            if truth.is_test_file(name, LANGUAGE):
                continue
            qualified, short = truth.names_of(s["id"])
            rows.append({"query_id": f"fixture-{len(rows):03}", "repo": FIXTURE, "symbol": s["id"],
                         "path": name, "qualname": qualified, "name": short, "kind": s["kind"],
                         "line": s["line"], "start": s["start"], "end": s["end"],
                         "questions": ["callers", "impact2"] if s["kind"] == "class"
                         else list(base.QUESTIONS)})
    return rows


# hono's tests cannot load Node's `stream` module from a folder whose path is exactly 49 characters
# long (48 and 50 work), which this copy's would be. The cause is in its test tool, not in the copy.
MUTANT_FOLDERS = {"hono-rename-unique": "hono-rename-unique-copy"}


def source_of(repo):
    if repo == FIXTURE:
        return base.PROJECT / "fixture" / LANGUAGE
    if "__" in repo:
        name = repo.replace("__", "-")
        copy = common.DATA / "mutants" / LANGUAGE / MUTANT_FOLDERS.get(name, name)
        return copy / pipeline.load_corpus(LANGUAGE)[repo.split("__")[0]].get("root", "")
    if LANGUAGE == "java":  # the clone, or the one module the key covers
        return java_static.source_root(pipeline.load_corpus(LANGUAGE)[repo])
    return pipeline.clone_dir(LANGUAGE, pipeline.load_corpus(LANGUAGE)[repo])


def symbols_by_file(root):
    """{path: its symbols}. Lines: `line` of the definition, `start`..`end` of the whole of it."""
    if LANGUAGE == "python":
        return {name: m.symbols for name, m in common.index_repo(root).items()}
    if LANGUAGE == "java":
        listing = java_static.list_symbols(root, common.DATA / "work" / "track_a-listing" / f"{Path(root).name}-java.json")
        return {rel: info["symbols"] for rel, info in listing["files"].items()}
    listing = ts_static.list_symbols(root, common.DATA / "work" / "track_a-listing" / f"{Path(root).name}.json")
    return {rel: info["symbols"] for rel, info in listing["files"].items()}


def definitions(modules):
    """Every definition, from its `def` line. A name defined twice (@overload stubs and the body,
    a property's getter and setter) is listed twice under one id; the truth files keep only one."""
    if LANGUAGE == "python":
        return [dict(s, start=s["line"]) for symbols in modules.values() for s in symbols]
    return [s for symbols in modules.values() for s in symbols]


def whole_span(query, modules):
    """The query with `start`..`end` covering every definition of its name."""
    same = [s for s in modules[query["path"]] if s["id"] == query["symbol"]]
    return dict(query, start=min(s["start"] for s in same), end=max(s["end"] for s in same))


def folded_by_file(root):
    """What the key folds away. TypeScript: named function expressions and object-literal members.
    Java: methods of anonymous classes."""
    out = common.DATA / "work" / "track_a-listing" / f"{Path(root).name}-{LANGUAGE}-folded.json"
    if LANGUAGE == "java":
        files = sorted(symbols_by_file(root))
        subprocess.run(["java", str(java_static.HERE / "ListFolded.java"), str(root), str(out), *files], check=True)
        return json.loads(out.read_text(encoding="utf-8"))
    subprocess.run(["node", str(ts_static.HERE / "list_folded.js"), str(ts_static.TYPESCRIPT), str(root),
                    str(out)], check=True)
    return json.loads(out.read_text(encoding="utf-8"))


def mapper(repo, copy):
    modules = symbols_by_file(source_of(repo))
    index = mapping.Index(definitions(modules), str(copy))
    index.add_files(modules)
    if LANGUAGE != "python":
        index.add_folded(folded_by_file(source_of(repo)))
    if LANGUAGE == "typescript":
        root = source_of(repo)
        index.add_outside(sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                                 if p.suffix in mapping.OUTSIDE and p.is_file() and not
                                 {"node_modules", ".git", "dist", "build", "coverage"} & set(p.relative_to(root).parts)))
    if LANGUAGE != "java":  # Java has no code outside a class
        for path in modules:
            index.add_variables(path, (source_of(repo) / path).read_bytes())
    return index


def record(adapter, index, query, question, raw, raw_file, seconds):
    """One line of answers.jsonl, from the raw output alone."""
    row = {"query_id": query["query_id"], "repo": query["repo"], "question": question,
           "symbol": query["symbol"], "raw_file": raw_file, "seconds": seconds,
           "answer": [], "unmapped": []}
    if question not in adapter.supports_in(LANGUAGE):
        return dict(row, status="unsupported")
    if "failed" in raw:
        return dict(row, status="error", note=raw["failed"])
    try:
        parsed = adapter.parse(question, query, raw)
    except Exception:  # a reply the adapter cannot read is an error to look at, not an answer
        return dict(row, status="error", note="parse: " + traceback.format_exc(limit=3)[-500:])
    nodes, unmapped, outside = set(), set(), set()
    for ref in parsed.refs:
        node = index.node(ref, fold=question != "callees")
        if not node and question != "callees":  # a callee that is a variable is no function
            node = index.module_variable(ref)
        if node:
            nodes.add(node)
        elif index.outside(ref) or (question == "callees" and index.is_folded(ref)):
            outside.add(ref.text or ref.name or ref.path)
        else:
            unmapped.add(ref.text or ref.name or ref.path)
    row = dict(row, status=parsed.status, answer=sorted(nodes), unmapped=sorted(unmapped),
               note=parsed.note)
    return dict(row, outside=sorted(outside)) if outside else row  # only where there is one


def read_raw(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def remove(path):
    def writable(function, name, _):
        os.chmod(name, stat.S_IWRITE)  # git's object files are read-only
        function(name)
    if path.exists():
        # The prefix lifts Windows' limit of 260 characters: Serena's Java server has longer paths.
        shutil.rmtree(("\\\\?\\" if os.name == "nt" else "") + str(path.resolve()), onexc=writable)


def fresh_copy(repo, tool):
    """Each tool indexes its own copy, with .git, and gets its own empty home."""
    root = WORK / tool / repo
    remove(root)
    (root / "work").mkdir(parents=True)
    copy = root / repo
    # Without installed dependencies, as for Python, where the clone holds none. The Eclipse files
    # are what our own Java key step (JDT LS) left in the clones; Serena's Java server reads them.
    shutil.copytree(source_of(repo), copy, ignore=shutil.ignore_patterns(
        "__pycache__", "node_modules", "target", ".classpath", ".project", ".settings", "replay_pid*.log"))
    parent = source_of(repo).parent / "pom.xml"
    if LANGUAGE == "java" and parent.exists():  # gson is one module; Maven reads its parent's file
        shutil.copy(parent, root / "pom.xml")
    env = base.environment(tool, root / "home")
    return copy, root / "work", env


def publish(repo, tool, out):
    """Answers, metadata and raw output (one gzip per cell) into results/; past the size limit
    only the raw output's hash."""
    target = PUBLISHED / repo / tool
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy(out / "answers.jsonl", target / "answers.jsonl")
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    meta.pop("other_processes", None)  # stays on this machine
    lines = [json.dumps({"raw_file": f.name, **read_raw(f)}, sort_keys=True)
             for f in sorted((out / "raw").glob("*.gz"))]
    packed = gzip.compress("".join(x + "\n" for x in lines).encode(), mtime=0)
    meta["raw_sha256"] = hashlib.sha256(packed).hexdigest()
    others = sum(p.stat().st_size for p in PUBLISHED.rglob("raw.jsonl.gz") if p.parent != target)
    meta["raw_published"] = others + len(packed) <= PUBLISH_LIMIT
    if meta["raw_published"]:
        (target / "raw.jsonl.gz").write_bytes(packed)
    else:
        (target / "raw.jsonl.gz").unlink(missing_ok=True)
    common.write_json(target / "meta.json", meta)


STOP_AFTER = 50  # a cell whose first 50 questions all time out is not asked further


def stopped_early(raw_files):
    """`raw_files`: where the raw replies to a cell's questions go, in asking order."""
    first = raw_files[:STOP_AFTER]
    return len(first) == STOP_AFTER and all(
        f.exists() and "TimeoutExpired" in read_raw(f).get("failed", "") for f in first)


def run_cell(repo, tool, args):
    out = folder(repo, tool, args)
    if args.force:
        remove(out)
    if "__" in repo:
        restart_if_changed(repo, out)
    (out / "raw").mkdir(parents=True, exist_ok=True)
    modules = symbols_by_file(source_of(repo))
    queries = [whole_span(q, modules) for q in queries_for(repo)]
    todo = [(q, question) for q in queries for question in q["questions"]]
    cls = ADAPTERS[tool]
    supports = cls.supports_in(LANGUAGE)
    if not supports:
        print(f"  {tool} does not support {LANGUAGE}: nothing to ask")
        return
    name_of = lambda q, question: f"{q['query_id']}.{question}.json.gz"  # noqa: E731
    missing = [(q, question) for q, question in todo
               if question in supports and not (out / "raw" / name_of(q, question)).exists()]
    meta_path = out / "meta.json"
    ordered = [out / "raw" / name_of(q, question) for q, question in todo if question in supports]
    if stopped_early(ordered):
        missing = []
    copy = WORK / tool / repo / repo
    adapter = cls(copy, WORK / tool / repo / "work", {}, LANGUAGE)
    if missing and not args.reparse:
        meter, clock = common.MemoryMeter(), time.monotonic()
        copy, work, env = fresh_copy(repo, tool)
        adapter = cls(copy, work, env, LANGUAGE)
        meta = {"tool": tool, "repo": repo, "started": common.now(),
                "queries_sha256": queries_hash(repo),
                "command": [sys.executable, *sys.argv], "other_processes": common.busiest_processes()}
        try:
            meta["index"] = adapter.index()
            meta["index_seconds"] = round(time.monotonic() - clock, 1)
            print(f"  indexed in {meta['index_seconds']}s", flush=True)
            for number, (query, question) in enumerate(missing, 1):
                started = time.monotonic()
                try:
                    raw = adapter.ask(question, query)
                except Exception as exc:  # timeout or crash: recorded as error, not as empty
                    raw = {"calls": [], "failed": f"{type(exc).__name__}: {exc}"[:500]}
                raw["seconds"] = round(time.monotonic() - started, 3)
                with gzip.open(out / "raw" / name_of(query, question), "wt", encoding="utf-8") as f:
                    json.dump(raw, f)
                if number % 50 == 0 or number == len(missing):
                    print(f"  {number}/{len(missing)} questions, {time.monotonic() - clock:.0f}s", flush=True)
                if stopped_early(ordered):
                    break
        finally:
            adapter.close()
        meta.update(finished=common.now(), wall_seconds=round(time.monotonic() - clock, 1),
                    peak_memory_mb=meter.peak_mb())
        common.write_json(meta_path, meta)
        shutil.copy(work / "index.log", out / "index.log") if (work / "index.log").exists() else None
    if stopped_early(ordered):
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {
            "tool": tool, "repo": repo,
            "queries_sha256": queries_hash(repo)}
        meta["stopped"] = f"the first {STOP_AFTER} questions all passed the {base.TIMEOUT}s time limit"
        common.write_json(meta_path, meta)
        print(f"  stopped: {meta['stopped']}")
    index = mapper(repo, copy)
    rows = []
    for query, question in todo:
        file = out / "raw" / name_of(query, question)
        if question in supports and not file.exists():
            continue
        raw = read_raw(file) if file.exists() else {"calls": []}
        rows.append(record(adapter, index, query, question, raw,
                           f"raw/{file.name}" if file.exists() else "", raw.get("seconds", 0)))
    common.write_jsonl(out / "answers.jsonl", rows)
    counts = {s: sum(r["status"] == s for r in rows) for s in ("ok", "not_found", "error", "unsupported")}
    print(f"  {len(rows)} of {len(todo)} answered: {counts}; "
          f"{sum(len(r['unmapped']) for r in rows)} unmapped entries")
    if repo != FIXTURE and not args.rerun:
        publish(repo, tool, out)


def mutant_cells(repos, tools):
    """Every kept mutant x tool, except where the tool has nothing on the untouched repo to compare with."""
    cells = []
    for repo in repos:
        records = sorted((PUBLISHED / "mutants").glob(f"{repo}-*.json"))
        if not records:
            print(f"[track_a] no mutants for {repo}: run track_a\\mutate.ps1 -Lang {LANGUAGE} -Repo {repo} first")
        for path in records:
            record = json.loads(path.read_text(encoding="utf-8"))
            for tool in tools:
                meta = PUBLISHED / repo / tool / "meta.json"
                if not ADAPTERS[tool].supports_in(LANGUAGE):
                    continue
                if not meta.exists():
                    print(f"[track_a] {repo} x {tool}: no result on the untouched repo, not asked")
                elif "stopped" in json.loads(meta.read_text(encoding="utf-8")):
                    print(f"[track_a] {repo} x {tool}: stopped on the untouched repo, not asked")
                elif record["kept"]:
                    cells.append((f"{repo}__{record['mutation']}", tool))
    return cells


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lang", default="python", choices=("python", "typescript", "java"))
    parser.add_argument("--repo", default="all")
    parser.add_argument("--tool", default="all")
    parser.add_argument("--max-jobs", type=int, default=1)
    parser.add_argument("--rerun", action="store_true")
    parser.add_argument("--mutants", action="store_true")
    parser.add_argument("--reparse", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    use_language(args.lang)
    corpus = list(pipeline.load_corpus(args.lang))
    names = lambda text: text.replace(",", " ").split()  # PowerShell turns `a,b` into `a b`  # noqa: E731
    repos = corpus if args.repo == "all" else names(args.repo)
    tools = list(ADAPTERS) if args.tool == "all" else names(args.tool)
    if unknown := [r for r in repos if r.split("__")[0] not in [*corpus, FIXTURE]] + [t for t in tools if t not in ADAPTERS]:
        parser.error(f"unknown: {unknown}; repos {corpus}, tools {list(ADAPTERS)}")
    if args.one:
        run_cell(repos[0], tools[0], args)
        return
    logs = base.CGB / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    flags = [f"--{f}" for f in ("rerun", "reparse", "force") if getattr(args, f)] + ["--lang", args.lang]

    def start(cell):
        repo, tool = cell
        log = logs / f"track_a-{repo}-{tool}{'-rerun' if args.rerun else ''}.log"  # repo names differ by language
        print(f"[track_a] {repo} x {tool} ... (log: {log})", flush=True)
        with open(log, "w", encoding="utf-8") as out:
            code = subprocess.run(
                [sys.executable, "-u", __file__, "--one", "--repo", repo, "--tool", tool, *flags],
                stdout=out, stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}).returncode
        tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-4:]
        print(f"[track_a] {repo} x {tool}: {'done' if code == 0 else f'FAILED ({code})'}")
        print("\n".join("    " + line for line in tail), flush=True)
        return code

    meter, clock = common.MemoryMeter(), time.monotonic()
    cells = [(r, t) for r in repos for t in tools]
    if args.mutants:
        cells = mutant_cells(repos, tools)
    with ThreadPoolExecutor(max_workers=max(1, args.max_jobs)) as pool:
        codes = list(pool.map(start, cells))
    print(f"[track_a] wall time {time.monotonic() - clock:.0f}s, peak memory {meter.peak_mb()} MB, "
          f"{sum(map(bool, codes))} of {len(cells)} cells failed")
    sys.exit(1 if any(codes) else 0)


if __name__ == "__main__":
    main()
