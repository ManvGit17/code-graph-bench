"""Java runtime truth: which repo method really called which while the repo's own tests ran.

    truth\\runtime.ps1 -Lang java -Repo fixture|commons-cli|spring-petclinic|gson

Maven runs the tests twice, untraced then traced. In the traced run a Java agent (agent/Agent.java,
agent/Hook.java) writes each caller/callee pair with Java's own names and line numbers. `Names`
then turns those into the ids of the static key. Rules in docs/truth-java.md.
"""
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import java_envs
import java_static
import pipeline

HERE = Path(__file__).resolve().parent
AGENT = HERE / "agent"
INITIALISERS = java_static.INITIALISERS
SCRIPTS = [Path(__file__), AGENT / "Agent.java", AGENT / "Hook.java", HERE / "ListSymbols.java",
           HERE.parent / "shared" / "pipeline.py"]
OUTPUTS = ("runtime.jsonl", "tests_covering.jsonl", "tests-summary.json", "meta_runtime.json")

Method = collections.namedtuple("Method", "owner name type file first chain_line chain_owner chain_type interface")


# --- running the tests ------------------------------------------------------

def build_agent(work_dir):
    """Compile the agent into a jar. Boot-Class-Path: the JVM loads Hook with the JDK's classes."""
    classes, jar = work_dir / "agent-classes", work_dir / "agent.jar"
    shutil.rmtree(classes, ignore_errors=True)
    classes.mkdir(parents=True)
    subprocess.run(["javac", "-d", str(classes), *map(str, sorted(AGENT.glob("*.java")))], check=True)
    manifest = work_dir / "manifest.txt"
    manifest.write_text("Premain-Class: Agent\nBoot-Class-Path: agent.jar\n", encoding="utf-8", newline="\n")
    subprocess.run(["jar", "--create", "--file", str(jar), "--manifest", str(manifest),
                    "-C", str(classes), "."], check=True)
    return jar


def agent_option(jar, root, raw_dir):
    """JAVA_TOOL_OPTIONS reaches the test process whatever the project's pom.xml sets."""
    return f"-javaagent:{jar}={root},{raw_dir}"


def outcomes(reports):
    """{test name: passed|failed|skipped} from Surefire's XML reports."""
    found = {}
    for path in sorted(reports.glob("TEST-*.xml")):
        for case in ET.parse(path).getroot().iter("testcase"):
            # An object printed without a toString() has a new number each run: Item@1b2c3d.
            name = re.sub(r"@[0-9a-f]{4,}", "@", f"{case.get('classname')}::{case.get('name')}")
            same = sum(1 for n in found if n == name or n.startswith(name + " #"))
            tags = {child.tag for child in case}
            found[name if not same else f"{name} #{same + 1}"] = (
                "failed" if tags & {"failure", "error"} else "skipped" if "skipped" in tags else "passed")
    return found


# These run only where Docker is up, and then start databases in it. The truth was recorded with
# Docker off, where they skip themselves.
NEEDS_DOCKER = {"spring-petclinic": ("MySqlIntegrationTests", "PostgresIntegrationTests")}


def run_tests(root, java_options=None, offline=False, left_out=(), options=()):
    """One `mvn test`. The untraced run may download the JUnit runner Maven needs; the traced
    run is offline, so both use the same files."""
    reports = root / "target" / "surefire-reports"
    shutil.rmtree(reports, ignore_errors=True)
    command = [str(java_envs.MAVEN), "-B", "-s", str(java_static.MAVEN_SETTINGS),
               *(["-o"] if java_options or offline else []),
               *(["-Dtest=" + ",".join(f"!{name}" for name in left_out)] if left_out else []), *options, "test"]
    env = {**os.environ, "MAVEN_OPTS": "-Xmx1g"}
    env.pop("JAVA_TOOL_OPTIONS", None)
    if java_options:
        env["JAVA_TOOL_OPTIONS"] = java_options
    clock = time.monotonic()
    code = subprocess.run(command, cwd=root, env=env).returncode
    found = outcomes(reports)
    if not found:
        raise SystemExit(f"Maven ran no tests (exit code {code})")
    return found, {"exit_code": code, "seconds": round(time.monotonic() - clock, 1), "command": command[1:]}


# --- the agent's output -----------------------------------------------------

class Raw:
    """The rows of every raw-<process id>.tsv: Maven may start more than one test process."""

    def __init__(self, folder):
        self.edges, self.covers, self.methods = set(), set(), {}
        self.files = sorted(folder.glob("raw-*.tsv"))
        if not self.files:
            raise SystemExit("the agent wrote nothing: no repo class was loaded with it")
        for path in self.files:
            lines = path.read_text(encoding="utf-8").splitlines()
            if lines[-1] != "END":
                raise SystemExit(f"{path} is cut short")
            rows = [line.split("\t") for line in lines[:-1]]
            errors = [r[1] for r in rows if r[0] == "X"]
            if errors:
                raise SystemExit(f"the agent could not change {len(errors)} classes, first: {errors[0]}")
            table = {int(r[1]): Method(*r[2:6], int(r[6]), int(r[7]), *r[8:11]) for r in rows if r[0] == "M"}
            self.methods.update({m[:3]: m for m in table.values()})
            for r in rows:
                if r[0] == "E":
                    self.edges.add((table[int(r[1])], self.methods[tuple(r[2:5])], int(r[5]), r[6] == "1"))
                elif r[0] == "C":
                    self.covers.add((table[int(r[1])], table.get(int(r[2]))))


def parameter_count(descriptor):
    """How many parameters `(ILjava/lang/String;[J)V` has: 3."""
    return len(re.findall(r"\[*(?:L[^;]+;|[A-Z])", descriptor[1:descriptor.index(")")]))


class Names:
    """From Java's compiled names and line numbers to the ids of the static key."""

    def __init__(self, listing):
        self.files = listing["files"]
        self.classes, self.members, self.initialisers = {}, {}, {}
        self.by_name = {}  # "Foo.java" -> its paths
        for rel, info in self.files.items():
            self.by_name.setdefault(rel.rsplit("/", 1)[-1], []).append(rel)
            for s in info["symbols"]:
                name = s["id"].split("::", 1)[1]
                if s["kind"] == "method":
                    self.members.setdefault((rel, name[:name.index("(")]), []).append(s)
                else:
                    self.classes[rel, name.replace(".", "$")] = s  # as compiled: Outer$Inner
            for site in info["sites"]:
                if site["caller"].endswith(INITIALISERS):
                    self.initialisers.setdefault(site["caller"].rsplit(".", 1)[0], []).append(site)
        # (caller, line) of every super(...) and this(...) written in the source
        self.chains = {(site["caller"], site["line"]) for info in self.files.values()
                       for site in info["sites"] if site["kind"] in ("super", "this")}

    def file_of(self, method):
        """The source file, or None for one written by the build (under target/)."""
        package, _, compiled = method.owner.rpartition(".")
        wanted = "/".join([*package.split("."), method.file]) if package else method.file
        found = [rel for rel in self.by_name.get(method.file, ()) if ("/" + rel).endswith("/" + wanted)]
        if len(found) > 1:  # the same file name in src/main and src/test: the one with this class
            found = [rel for rel in found if any(
                r == rel and (compiled + "$").startswith(name + "$") for r, name in self.classes)]
        if len(found) > 1:
            raise SystemExit(f"{method.owner} could be in any of {found}")
        return found[0] if found else None

    def class_of(self, method, rel):
        """The named class that declares it; None for an anonymous or local class."""
        return self.classes.get((rel, method.owner.rpartition(".")[2]))

    def interface_of(self, method):
        """The repo interface that `new Shape() { ... }` names, or None. Entering the anonymous
        class's constructor is the only sign of it: an interface has none of its own."""
        if method.name != "<init>" or not is_anonymous(method) or not method.interface:
            return None
        package, _, compiled = method.interface.rpartition(".")
        folder = "/" + package.replace(".", "/") + "/"
        found = [s["id"] for (rel, name), s in self.classes.items()
                 if name == compiled and ("/" + rel.rpartition("/")[0] + "/").endswith(folder)]
        return found[0] if len(found) == 1 else None

    def symbol_of(self, method, rel):
        """The method's own symbol, or None: folded into another, or not written in the source."""
        owner = self.class_of(method, rel)
        if owner is None or method.name.startswith("lambda$"):
            return None
        qualified = f"{owner['id'].split('::', 1)[1]}.{method.name}"
        found = [s for s in self.members.get((rel, qualified), ()) if s["start"] <= method.first <= s["end"]]
        if len(found) > 1:  # overloads on one line
            count = parameter_count(method.type)
            found = [s for s in found if parameters_written(s["id"]) == count]
        return found[0] if len(found) == 1 else None

    def around(self, method, rel, line):
        """The method or initialiser whose source holds this line: where folded code belongs."""
        holding = [s for s in self.files[rel]["symbols"]
                   if s["kind"] == "method" and s["start"] <= line <= s["end"]]
        if holding:
            return max(holding, key=lambda s: s["start"])["id"]
        classes = [s for s in self.files[rel]["symbols"]
                   if s["kind"] != "method" and s["start"] <= line <= s["end"]]
        if not classes:
            return None
        cls = max(classes, key=lambda s: s["start"])["id"]
        # Static or instance? As the nearest call written in an initialiser of this class. Not the
        # same line: Java numbers `(Cast)\n new C()` by its first line, the listing by the name's.
        sites = self.initialisers.get(cls)
        if sites:
            return min(sites, key=lambda site: abs(site["line"] - line))["caller"]
        static = method.name.startswith("lambda$static$") or method.name == "<clinit>"
        return cls + (".<clinit>" if static else ".<initializer>")

    def caller(self, method, rel, line):
        """The id a call on this line of this compiled method belongs to, or None."""
        owner = self.class_of(method, rel)
        if owner is None or method.name.startswith("lambda$"):
            return self.around(method, rel, line)
        if method.name == "<clinit>":
            return owner["id"] + ".<clinit>"
        symbol = self.symbol_of(method, rel)
        if method.name == "<init>" and not (symbol and symbol["start"] <= line <= symbol["end"]):
            return owner["id"] + ".<initializer>"  # field initialisers are compiled into constructors
        return symbol["id"] if symbol else None


def parameters_written(symbol_id):
    inside = symbol_id[symbol_id.rindex("(") + 1:-1]
    return inside.count(",") + 1 if inside else 0


def is_anonymous(method):
    return re.search(r"\$\d+$", method.owner) is not None


def is_chained(callee, caller, line):
    """Did the caller's this(...) or super(...) enter this constructor?"""
    if caller.name != "<init>" or (line, callee.owner) != (caller.chain_line, caller.chain_owner):
        return False
    # For Java 8, a private constructor of another nested class is reached through a hidden one
    # with an extra last parameter of an unnamed class: (FieldsData) becomes (FieldsData,Factory$1).
    hidden = re.escape(callee.type[:-2]) + r"L[^;]+\$\d+;\)V"
    return caller.chain_type == callee.type or re.fullmatch(hidden, caller.chain_type) is not None


def constructor_edge(names, callee, callee_rel, caller, caller_id, line):
    """(target id, kind) for an entered constructor, or (None, why it is no edge)."""
    cls, symbol = names.class_of(callee, callee_rel), names.symbol_of(callee, callee_rel)
    if is_chained(callee, caller, line) and not is_anonymous(caller):  # this(...) or super(...)
        if (caller_id, line) not in names.chains:
            return None, "super() that nobody wrote"
        return (symbol["id"], "call") if symbol else (None, "super() of a class with no constructor written")
    if cls["type"] == "enum":
        return None, "enum constant"  # `FAST(1)` is not a written call in the static key either
    return cls["id"], "ctor"


def translate(raw, names, tests):
    """Edges and tests-covering rows in the static key's ids, and what was left out and why."""
    edges, covering, dropped, examples = {}, {}, collections.Counter(), {}

    def drop(why, method):
        dropped[why] += 1
        examples.setdefault(why, set()).add(f"{method.owner}.{method.name}{method.type}")

    def written(method, rel):
        """Why a method with no symbol of its own has none."""
        if rel is None:
            return "source file written by the build"
        if names.class_of(method, rel) is None or method.name.startswith(("lambda$", "<clinit>")):
            return "folded into the code around it"
        cls = names.class_of(method, rel)
        implicit = {"<init>", *cls.get("implicit", ())}
        if cls["type"] == "record":
            implicit |= {"toString", "equals", "hashCode"}
        return "written by Java itself" if method.name in implicit else "NOT MATCHED"

    for callee, caller, line, external in raw.edges:
        rel, caller_rel = names.file_of(callee), names.file_of(caller)
        symbol = rel and names.symbol_of(callee, rel)
        is_constructor = callee.name == "<init>" and rel and names.class_of(callee, rel)
        interface = names.interface_of(callee)
        if not symbol and not is_constructor and not interface:
            drop(written(callee, rel), callee)
            continue
        source = caller_rel and names.caller(caller, caller_rel, line)
        if not source:
            drop("caller " + written(caller, caller_rel), caller)
            continue
        if interface:
            target, kind = interface, "ctor"
        elif is_constructor:
            target, kind = constructor_edge(names, callee, rel, caller, source, line)
            if target is None:
                drop(kind, callee)
                continue
        else:
            target, kind = symbol["id"], "call"
        edge = edges.setdefault((source, target), {"kinds": set(), "lines": set(), "direct": False})
        edge["kinds"] |= {kind, "module"} if source.endswith(INITIALISERS) else {kind}
        edge["lines"].add(line)
        edge["direct"] |= not external

    outside_tests = 0
    for callee, root in raw.covers:
        rel, root_rel = names.file_of(callee), root and names.file_of(root)
        symbol, test = rel and names.symbol_of(callee, rel), root_rel and names.symbol_of(root, root_rel)
        if symbol and test and test["id"] in tests:
            covering.setdefault(symbol["id"], set()).add(test["id"])
        elif symbol:
            outside_tests += 1
    rows = [{"from": a, "to": b, "lines": sorted(e["lines"]),
             "kinds": sorted(e["kinds"] | (set() if e["direct"] else {"via_external"}))}
            for (a, b), e in sorted(edges.items())]
    return rows, [{"function": f, "tests": sorted(t)} for f, t in sorted(covering.items())], {
        "dropped_pairs": dict(sorted(dropped.items())),
        "dropped_examples": {why: sorted(found)[:5] for why, found in sorted(examples.items())},
        "not_matched": sorted(examples.get("NOT MATCHED", ())),
        "covered_outside_a_test": outside_tests}


# --- one repository -----------------------------------------------------------

def count(found):
    values = list(found.values())
    return {k: values.count(k) for k in ("passed", "failed", "skipped")}


def trace(root, out_dir, repo, work_dir):
    """Write runtime.jsonl, tests_covering.jsonl, tests-summary.json and meta_runtime.json."""
    meter, clock, started = pipeline.MemoryMeter(), time.monotonic(), pipeline.now()
    others = pipeline.busiest_processes()
    raw_dir = work_dir / "raw"
    shutil.rmtree(raw_dir, ignore_errors=True)
    raw_dir.mkdir(parents=True)
    for name in OUTPUTS:
        (out_dir / name).unlink(missing_ok=True)
    listing = java_static.list_symbols(root, work_dir / "listing.json")
    tests = {s["id"] for info in listing["files"].values() for s in info["symbols"] if s.get("test")}
    plain, plain_run = run_tests(root)
    traced, traced_run = run_tests(root, agent_option(build_agent(work_dir), root, raw_dir))
    raw = Raw(raw_dir)
    edges, covering, notes = translate(raw, Names(listing), tests)
    if not edges:
        raise SystemExit("no edges recorded")
    summary = {"untraced": count(plain), "traced": count(traced),
               "differences": {n: [plain.get(n), traced.get(n)] for n in sorted(plain.keys() | traced.keys())
                               if plain.get(n) != traced.get(n)},
               "failed_untraced": sorted(n for n, v in plain.items() if v == "failed"),
               "skipped_untraced": sorted(n for n, v in plain.items() if v == "skipped")}
    pipeline.write_jsonl(out_dir / "runtime.jsonl", edges)
    pipeline.write_jsonl(out_dir / "tests_covering.jsonl", covering)
    pipeline.write_json(out_dir / "tests-summary.json", summary)
    kinds = collections.Counter(kind for e in edges for kind in e["kinds"])
    versions = java_static.tool_versions()
    pipeline.write_json(out_dir / "meta_runtime.json", {
        "repo_url": repo.get("url"), "commit": repo.get("commit"), "scope": repo.get("root", ""),
        "files_sha256": java_static.files_hash(root, listing["files"]),
        "scripts_sha256": {p.name: pipeline.sha256_file(p) for p in SCRIPTS},
        "java_version": versions["java_version"], "maven_version": java_envs.MAVEN_VERSION,
        "untraced_run": plain_run, "traced_run": traced_run, "test_processes": len(raw.files),
        "command": [sys.executable, *sys.argv], "started": started, "other_processes": others,
        "counts": {"edges": len(edges), "edges_by_kind": dict(kinds), "functions_covered": len(covering),
                   "tests": summary["traced"], **notes},
        "finished": pipeline.now(), "wall_seconds": round(time.monotonic() - clock, 1),
        "peak_memory_mb": meter.peak_mb()})
    print(f"untraced {summary['untraced']} in {plain_run['seconds']}s")
    print(f"traced   {summary['traced']} in {traced_run['seconds']}s; {len(summary['differences'])} differences")
    print(f"{len(edges)} edges, {len(covering)} functions covered, {len(notes['not_matched'])} not matched")


def run_one(repo, force):
    out = java_static.TRUTH_DIR / repo["name"]
    files = [out / n for n in OUTPUTS]
    if not force and all(f.exists() for f in files):
        if json.loads(files[-1].read_text(encoding="utf-8"))["commit"] == repo["commit"]:
            print("already done (use -Force to redo)")
            return
    work = pipeline.DATA / "work" / "truth-runtime" / pipeline.repo_key(repo)
    if repo is java_envs.FIXTURE:  # a copy, so nothing is written into the project
        root = work / "java"
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(pipeline.PROJECT / "fixture" / "java", root)
    else:
        root = java_static.source_root(repo)
        if not (pipeline.clone_dir("java", repo) / ".git").exists():
            raise SystemExit(f"not cloned yet: {pipeline.clone_dir('java', repo)}")
    trace(root, out, repo, work)
    if repo is not java_envs.FIXTURE:
        pipeline.publish("java", repo["name"], files)


if __name__ == "__main__":
    pipeline.drive(Path(__file__).resolve(), "runtime-java", run_one,
                   {"fixture": java_envs.FIXTURE, **pipeline.load_corpus("java")})
