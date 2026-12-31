"""TypeScript runtime truth: which repo function really called which while the repo's own tests ran.

    truth\\runtime.ps1 -Lang typescript -Repo zustand|h3|hono

The repo is copied to D:\\cgb-data\\work\\truth-runtime. Vitest runs the tests twice there: first
unchanged, then with one statement added to every named function (instrument.js), which reads the
call stack (hook.mjs). `Names` turns the stack positions into the ids of the static key.
Rules in docs/truth-typescript.md.
"""
import collections
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import ts_static  # first: it puts truth/shared on the path
import pipeline

HERE = Path(__file__).resolve().parent
SCRIPTS = [Path(__file__), HERE / "instrument.js", HERE / "hook.mjs", HERE / "list_symbols.js",
           HERE.parent / "shared" / "pipeline.py"]
OUTPUTS = ("runtime.jsonl", "tests_covering.jsonl", "no_body.json", "tests-summary.json", "meta_runtime.json")
WORKERS = 2  # Vitest would use most of the processor; the machine has to stay usable
TIME_LIMIT = 600  # seconds for one run of a repo's tests
TEST_TIME_LIMIT = 120_000  # milliseconds for one test: recording makes the few huge ones slow
# Test files left out of both runs. h3's opens ten pages in the real browser; the fake SystemRoot it
# sets to prevent that stops Node itself from starting on Windows.
LEFT_OUT = {"h3": ["test/unit/cli.test.ts"]}
INITIALISER = "instance_members_initializer"  # V8's name for the code that sets an object's fields


# --- the copy ---------------------------------------------------------------

def is_link(path):
    return path.is_symlink() or os.path.isjunction(path)


def remove_copy(copy):
    """The links go first, so that deleting the copy never reaches the clone's packages."""
    unlink_packages(copy)
    if copy.exists():
        shutil.rmtree(copy)


def unlink_packages(copy):
    modules = copy / "node_modules"
    if modules.is_dir():
        for entry in modules.iterdir():
            if is_link(entry):
                os.unlink(entry)


def make_copy(clone, copy, packages=None):
    """The repo without its history. node_modules is a new folder of links to the clone's
    packages. h3 has a package link to itself: in the copy it points to the copy."""
    remove_copy(copy)
    shutil.copytree(clone, copy, ignore=shutil.ignore_patterns("node_modules", ".git"))
    link_packages(clone, copy, packages)


def link_packages(clone, copy, packages=None):
    (copy / "node_modules").mkdir()
    for entry in sorted((packages or clone / "node_modules").iterdir()):
        target, link = entry.resolve(), copy / "node_modules" / entry.name
        if entry.is_dir():
            itself = target == clone.resolve()
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(copy if itself else target)],
                           check=True, stdout=subprocess.DEVNULL)
        elif entry.is_file():
            shutil.copy2(entry, link)


def instrument(copy, listing_file, out_file):
    subprocess.run(["node", str(HERE / "instrument.js"), str(ts_static.TYPESCRIPT), str(copy),
                    str(listing_file), str(out_file)], check=True)
    return json.loads(out_file.read_text(encoding="utf-8"))


# --- running the tests ------------------------------------------------------

def hook_environment(copy, raw_dir):
    return {"NODE_OPTIONS": f"--import {(HERE / 'hook.mjs').as_uri()}",
            "CGB_ROOT": str(copy.resolve()), "CGB_OUT": str(raw_dir)}


def outcomes(report, copy):
    """{test file > test name: results} from Vitest's JSON report. hono runs some files under
    two settings, so a name can have more than one result."""
    found = {}
    for suite in json.loads(report.read_text(encoding="utf-8"))["testResults"]:
        path = Path(suite["name"])
        rel = path.relative_to(copy.resolve()).as_posix() if path.is_relative_to(copy.resolve()) else suite["name"]
        for case in suite["assertionResults"]:
            status = case["status"] if case["status"] in ("passed", "failed") else "skipped"
            found.setdefault(f"{rel} > {case['fullName']}", []).append(status)
        if not suite["assertionResults"]:  # the file itself did not load, or holds no test
            found.setdefault(rel, []).append("failed" if suite["status"] == "failed" else "skipped")
    return {name: sorted(results) for name, results in found.items()}


def run_tests(copy, report, left_out=(), extra_env=None):
    """One `vitest run`, with coverage and type checking off."""
    report.unlink(missing_ok=True)
    command = ["node", "node_modules/vitest/vitest.mjs", "run", "--coverage.enabled=false",
               "--typecheck.enabled=false", f"--maxWorkers={WORKERS}", f"--testTimeout={TEST_TIME_LIMIT}",
               *(f"--exclude={file}" for file in left_out), "--reporter=json",
               f"--outputFile={report}"]
    env = {**os.environ, **(extra_env or {})}
    clock = time.monotonic()
    low = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)  # the workers inherit it
    code = subprocess.run(command, cwd=copy, env=env, creationflags=low, timeout=TIME_LIMIT).returncode
    if not report.exists():
        raise SystemExit(f"Vitest wrote no report (exit code {code})")
    found = outcomes(report, copy)
    if not found:
        raise SystemExit(f"Vitest ran no tests (exit code {code})")
    return found, {"exit_code": code, "seconds": round(time.monotonic() - clock, 1), "command": command[1:-1]}


def count(found):
    results = collections.Counter(r for several in found.values() for r in several)
    return {k: results[k] for k in ("passed", "failed", "skipped")}


# --- from stack positions to ids --------------------------------------------

Frame = collections.namedtuple("Frame", "file line column is_constructor between function")


def read_raw(folder):
    """(events, covers, problems) from every raw-<process id>.jsonl, each row once per process."""
    paths = sorted(folder.glob("raw-*.jsonl"))
    if not paths:
        raise SystemExit("the hook wrote nothing: no repo function ran with it")
    events, covers, problems = set(), set(), collections.Counter()
    for path in paths:
        lines = path.read_text(encoding="utf-8").split("\n")
        for line in lines[:-1]:  # every full row ends with a line break
            row = json.loads(line)
            if "h" in row:
                events.add((row["h"], tuple(Frame(*f) for f in row["s"]), path.name))
            elif "c" in row:
                covers.add((row["c"], row["t"]))
            else:
                problems[row["x"]] += 1
        if lines[-1]:
            problems[f"{path.name}: last row is cut short"] += 1
    return events, covers, problems


class Names:
    """What instrument.js wrote down about each file, to place a stack position in it."""

    def __init__(self, sites):
        self.hooks, self.files = sites["hooks"], sites["files"]

    def original(self, frame):
        """The position before instrument.js added text to that line."""
        column = frame.column
        for line, start, length in self.files[frame.file]["inserts"]:
            if line == frame.line and column >= start + length:
                column -= length  # `inserts` goes left to right, so `start` compares to the original
            elif line == frame.line and column > start:
                column = start
        return [frame.line, column]

    def function_at(self, frame):
        """The innermost named function around the position, else the file's module code."""
        if frame.file not in self.files:
            return None
        here = self.original(frame)
        around = [s for s in self.files[frame.file]["scopes"] if s["start"] <= here < s["end"]]
        return max(around, key=lambda s: s["start"])["id"] if around else f"{frame.file}::<module>"

    def nobody_wrote(self, frame):
        """Is this the constructor of a class that has none in the source? V8 places it at the
        class's first line."""
        if not frame.is_constructor or frame.file not in self.files:
            return False
        here = self.original(frame)
        return any(c["start"] <= here < c["end"] for c in self.files[frame.file]["classes"])

    def at_super(self, frame):
        return frame.file in self.files and self.original(frame) in self.files[frame.file]["supers"]


def translate(raw, names):
    """(edges, tests covering each function, notes)."""
    events, covers, problems = raw
    edges, dropped, misplaced, lost = {}, collections.Counter(), set(), collections.defaultdict(set)
    # The first frame is the function itself. If its position says otherwise, that process has lost
    # the file's line numbers. Vitest does so when a test mocks a file and asks for the original.
    for number, frames, process in events:
        hook = names.hooks[number]
        if hook["kind"] != "class" and names.function_at(frames[0]) != hook["id"]:
            misplaced.add(hook["id"])
            lost[process].add(frames[0].file)
    for number, frames, unreadable in sorted({(n, f, tuple(sorted(lost[p]))) for n, f, p in events}):
        hook = names.hooks[number]
        callee, kind = hook["id"], hook["kind"]
        own, callers = frames[0], list(frames[1:])
        if kind == "class" and INITIALISER in own.function and callers:
            callers.pop(0)  # its own constructor, which nobody wrote
        if not callers:
            dropped["no repo code called it"] += 1
            continue
        caller = callers[0]
        if caller.file in unreadable:
            dropped["the caller's line number was lost"] += 1
            continue
        making = kind in ("class", "constructor")
        if making and names.nobody_wrote(caller):
            dropped["super() that nobody wrote"] += 1
            continue
        if making and names.at_super(caller):
            if kind == "class":
                dropped["super() to a class without a constructor"] += 1
                continue
            kinds = {"call"}  # points at the base class's constructor, as in the static key
        elif making:  # `new C()` points at the class
            callee = callee.removesuffix(".constructor")
            kinds = {"ctor"}
        else:
            kinds = {"property"} if kind == "accessor" else set()
        source = names.function_at(caller)
        if source is None:
            dropped["called from a file the key does not read"] += 1
            continue
        if source.endswith("::<module>"):
            kinds.add("module")
        edge = edges.setdefault((source, callee), {"kinds": set(), "lines": set(), "direct": False})
        edge["kinds"] |= kinds or {"call"}
        edge["lines"].add(caller.line)
        # A generator's body starts at the first next(), so that built-in is no detour.
        edge["direct"] |= caller.between == 0 or (caller.between == 1 and hook["generator"])
    covering = {}
    for number, test in covers:
        hook = names.hooks[number]
        covering.setdefault(hook["id"], set()).add(test)
        if hook["kind"] == "constructor":
            covering.setdefault(hook["id"].removesuffix(".constructor"), set()).add(test)
    rows = [{"from": a, "to": b, "lines": sorted(e["lines"]),
             "kinds": sorted(e["kinds"] | (set() if e["direct"] else {"via_external"}))}
            for (a, b), e in sorted(edges.items())]
    return rows, [{"function": f, "tests": sorted(t)} for f, t in sorted(covering.items())], {
        "dropped": dict(sorted(dropped.items())), "misplaced": sorted(misplaced), "problems": dict(problems)}


def without_body(listing, sites):
    """Symbols that got no hook, because there is no code to run: interface methods and the like."""
    hooked = {h["id"] for h in sites["hooks"]} | {
        h["id"].removesuffix(".constructor") for h in sites["hooks"] if h["kind"] == "constructor"}
    return sorted({s["id"] for info in listing["files"].values() for s in info["symbols"]} - hooked)


# --- one repository -----------------------------------------------------------

def trace(clone, out_dir, repo, work_dir, packages=None):
    """Write runtime.jsonl, tests_covering.jsonl, no_body.json, tests-summary.json, meta_runtime.json."""
    meter, clock, started = pipeline.MemoryMeter(), time.monotonic(), pipeline.now()
    others = pipeline.busiest_processes()
    copy, raw_dir, left_out = work_dir / "repo", work_dir / "raw", LEFT_OUT.get(repo.get("name"), [])
    for name in OUTPUTS:
        (out_dir / name).unlink(missing_ok=True)
    if raw_dir.exists():
        shutil.rmtree(raw_dir)
    raw_dir.mkdir(parents=True)
    print("copying the repo", flush=True)
    make_copy(clone, copy, packages)
    listing = ts_static.list_symbols(copy, work_dir / "listing.json")
    files_sha256 = ts_static.files_hash(copy, listing["files"])
    print("running the tests unchanged", flush=True)
    plain, plain_run = run_tests(copy, work_dir / "report-untraced.json", left_out)
    sites = instrument(copy, work_dir / "listing.json", work_dir / "sites.json")
    print("running the tests with the hook", flush=True)
    traced, traced_run = run_tests(copy, work_dir / "report-traced.json", left_out,
                                   hook_environment(copy, raw_dir))
    raw = read_raw(raw_dir)
    edges, covering, notes = translate(raw, Names(sites))
    if not edges:
        raise SystemExit("no edges recorded")
    no_body = without_body(listing, sites)
    summary = {"untraced": count(plain), "traced": count(traced),
               "differences": {n: [plain.get(n), traced.get(n)] for n in sorted(plain.keys() | traced.keys())
                               if plain.get(n) != traced.get(n)},
               "failed_untraced": sorted(n for n, v in plain.items() if "failed" in v),
               "skipped_untraced": sorted(n for n, v in plain.items() if "skipped" in v)}
    pipeline.write_jsonl(out_dir / "runtime.jsonl", edges)
    pipeline.write_jsonl(out_dir / "tests_covering.jsonl", covering)
    pipeline.write_json(out_dir / "no_body.json", no_body)
    pipeline.write_json(out_dir / "tests-summary.json", summary)
    kinds = collections.Counter(kind for e in edges for kind in e["kinds"])
    pipeline.write_json(out_dir / "meta_runtime.json", {
        "repo_url": repo.get("url"), "commit": repo.get("commit"), "files_sha256": files_sha256,
        "scripts_sha256": {p.name: pipeline.sha256_file(p) for p in SCRIPTS},
        "node_version": subprocess.run(["node", "--version"], capture_output=True, text=True,
                                       check=True).stdout.strip(),
        "vitest_version": json.loads((copy / "node_modules" / "vitest" / "package.json")
                                     .read_text(encoding="utf-8"))["version"],
        "typescript_version": listing["typescript"],
        "test_files_left_out": left_out, "untraced_run": plain_run, "traced_run": traced_run,
        "command": [sys.executable, *sys.argv], "started": started, "other_processes": others,
        "counts": {"edges": len(edges), "edges_by_kind": dict(kinds), "functions_covered": len(covering),
                   "hooks": len(sites["hooks"]), "symbols_without_body": len(no_body),
                   "tests": summary["traced"], **notes},
        "finished": pipeline.now(), "wall_seconds": round(time.monotonic() - clock, 1),
        "peak_memory_mb": meter.peak_mb()})
    print(f"untraced {summary['untraced']} in {plain_run['seconds']}s")
    print(f"traced   {summary['traced']} in {traced_run['seconds']}s; {len(summary['differences'])} differences")
    print(f"{len(edges)} edges, {len(covering)} functions covered, {len(notes['misplaced'])} misplaced, "
          f"{len(notes['problems'])} problems")


def run_one(repo, force):
    out = ts_static.TRUTH_DIR / repo["name"]
    files = [out / n for n in OUTPUTS]
    if not force and all(f.exists() for f in files):
        if json.loads(files[-1].read_text(encoding="utf-8"))["commit"] == repo["commit"]:
            print("already done (use -Force to redo)")
            return
    clone = pipeline.clone_dir("typescript", repo)
    if not (clone / "node_modules" / "vitest").exists():
        raise SystemExit(f"not cloned or not installed yet: {clone}")
    trace(clone, out, repo, pipeline.DATA / "work" / "truth-runtime" / pipeline.repo_key(repo))
    pipeline.publish("typescript", repo["name"], files)


if __name__ == "__main__":
    pipeline.drive(Path(__file__).resolve(), "runtime-typescript", run_one,
                   pipeline.load_corpus("typescript"))
