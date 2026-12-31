"""Mutant copies of the TypeScript and Java projects (docs/plans/phase-3b-part6.md). A heavy step.

    track_a\\mutate.ps1 -Lang typescript -Repo zustand
    python track_a/mutate_lines.py check zustand move     is the mapped key right? (one mutant)

As mutate.py does for Python: three copies per project, each changing up to 20 functions or methods
that have a caller. The projects' own language servers do the work:

    rename-unique     the server's rename, to a name used nowhere
    rename-collision  the server's rename, to the name of an unrelated function elsewhere
    move              TypeScript: the function goes to a new file, and the old file re-exports it
                      Java: a class goes to a new package, and the server updates the imports

A copy must compile as before and its tests must give the same counts. What was done is recorded in
results/track_a/<language>/mutants/<repo>-<mutation>.json.
"""
import json
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]

import run  # noqa: E402  (first: it puts the truth and adapters folders on the path)
import java_runtime  # noqa: E402
import java_static  # noqa: E402
import pipeline  # noqa: E402
import truth  # noqa: E402
import ts_runtime  # noqa: E402
import ts_static  # noqa: E402
from lsp import LanguageServer, LspError  # noqa: E402
from mutate import (MINIMUM, MUTATIONS, PER_MUTATION, SEED, apply_edits, offset, passing, read,  # noqa: E402
                    write)

SKIP_DIRS = {".git", "node_modules", "dist", "build", "coverage", "target"}
LEAVE_OUT = shutil.ignore_patterns("node_modules", "target", ".classpath", ".project", ".settings", "replay_pid*.log")
CODE = {"typescript": {".ts", ".tsx", ".mts", ".cts", ".js", ".mjs", ".cjs", ".jsx"}, "java": {".java"}}
OTHER = {".json", ".html", ".xml", ".properties", ".yml", ".yaml"}  # a name can also be written here
TSCONFIGS = {"hono": ("tsconfig.build.json", "tsconfig.spec.json")}  # its tsconfig.json only lists these
HARMLESS = {"Deprecated", "SuppressWarnings", "Nullable", "SafeVarargs"}  # annotations nothing acts on
# A longer name wraps a line elsewhere, a moved function leaves an import behind, and a private
# function must be exported to be moved, which `isolatedDeclarations` only allows with a written
# return type. None of this changes what the code does, so it does not count as a broken copy.
NO_STYLE_CHECKS = {
    "java": ("-Dspring-javaformat.validate.skip=true", "-Dcheckstyle.skip=true"),
    "typescript": ("--isolatedDeclarations", "false", "--noUnusedLocals", "false"),
}
# gson's build stops at any warning, and one warning is about names. Only its pom.xml can turn that off.
WARNINGS_ARE_ERRORS = ("<failOnWarning>true</failOnWarning>", "<failOnWarning>false</failOnWarning>")
IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*")
STRING_OR_COMMENT = re.compile(r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|//[^\n]*|/\*.*?\*/""", re.S)
JAVA_TYPE = re.compile(r"\b(?:class|interface|enum|record)\s+(\w+)([^{;]*)\{")


# --- reading the project ------------------------------------------------------

def words(text):
    """Every identifier of one source file, also inside strings, but not in comments."""
    return set(IDENTIFIER.findall(STRING_OR_COMMENT.sub(lambda m: m.group(1) or " ", text)))


def short(node):
    return truth.names_of(node)[1]


def property_name(name):
    """`getOwner` is also reached as `owner`, from templates and by libraries that read beans."""
    found = re.match(r"(?:get|is|set)([A-Z])(.*)", name)
    return found.group(1).lower() + found.group(2) if found else None


class Project:
    """What the copy at `root` defines, and which names its files use."""

    def __init__(self, language, root, listing):
        self.language, self.root = language, Path(root)
        self.symbols, self.defined = {}, {}  # id -> symbol; short name -> ids
        for info in listing["files"].values():
            for s in info["symbols"]:
                self.symbols.setdefault(s["id"], s)
                self.defined.setdefault(short(s["id"]), set()).add(s["id"])
        self.words, self.loose = {}, set()  # code file -> its names; names in strings and other files
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root)
            if set(rel.parts) & SKIP_DIRS or path.suffix not in CODE[language] | OTHER or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix in CODE[language]:
                self.words[rel.as_posix()] = words(text)
                strings = " ".join(m.group(1) or "" for m in STRING_OR_COMMENT.finditer(text))
                self.loose.update(IDENTIFIER.findall(strings))
            else:
                self.loose.update(IDENTIFIER.findall(text))
        self.family = self.families() if language == "java" else {}

    def families(self):
        """Java: type name -> a set shared by all types related through extends or implements."""
        family = {}
        for rel in self.words:
            for name, header in JAVA_TYPE.findall(STRING_OR_COMMENT.sub(" ", read(self.root / rel))):
                merged = {name}
                for related in {name, *IDENTIFIER.findall(header)}:
                    merged |= family.get(related, {related})
                for member in merged:
                    family[member] = merged
        return family

    def annotations(self, node):
        path, symbol = node.split("::")[0], self.symbols[node]
        lines = read(self.root / path).split("\n")[symbol["start"] - 1:symbol["line"]]
        return set(re.findall(r"@(\w+)", "\n".join(lines))) - HARMLESS

    def refusal(self, node):
        """Why this symbol cannot be renamed, or an empty string."""
        name, symbol = short(node), self.symbols[node]
        if symbol.get("constructs") or symbol["kind"] == "class":
            return "a constructor"
        if not IDENTIFIER.fullmatch(name):
            return "its name is not a plain word"
        if len(self.defined[name]) > 1:
            return "its name is defined in more than one place"
        if self.language == "java":
            if found := self.annotations(node):
                return "it overrides a library's method" if "Override" in found else "a framework may call it"
            if property_name(name) in self.loose:
                return "its bean property is named in a string or a template"
        if name in self.loose:
            return "its name is in a string or a config file"
        return ""


# --- the language servers -----------------------------------------------------

def uri_edits(reply, root):
    """{file: {(line, column, end line, end column, new text)}} of a WorkspaceEdit, or None if it
    reaches outside the project."""
    changes = {uri: list(edits) for uri, edits in ((reply or {}).get("changes") or {}).items()}
    for change in (reply or {}).get("documentChanges") or []:
        if "textDocument" in change:
            changes.setdefault(change["textDocument"]["uri"], []).extend(change["edits"])
    found = {}
    for uri, edits in changes.items():
        file = java_static.uri_path(uri)
        if not file.is_relative_to(root):
            return None
        found.setdefault(file.relative_to(root).as_posix(), set()).update(
            (e["range"]["start"]["line"], e["range"]["start"]["character"],
             e["range"]["end"]["line"], e["range"]["end"]["character"], e["newText"]) for e in edits)
    return found


def word_edits(text, edit):
    """One edit per changed word. The Java server returns a single edit from the first changed word
    of a file to the last, so two renames in one file would overwrite each other. It also writes
    \\n for the file's \\r\\n; the file keeps its own."""
    line, column, end_line, end_column, new = edit
    lines = text.split("\n")
    old = lines[line:end_line + 1]
    old[-1] = old[-1][:offset(old[-1], end_column)]
    old[0] = old[0][offset(old[0], column):]
    before, after = (re.findall(r"[\w$]+|\r?\n|[^\w$]", s) for s in ("\n".join(old), new))
    if len(before) != len(after):
        return {edit}  # more than words changed
    found = set()
    for word, other in zip(before, after):
        if word.endswith("\n") != other.endswith("\n"):
            return {edit}
        if word.endswith("\n"):
            line, column = line + 1, 0
            continue
        width = len(word.encode("utf-16-le")) // 2
        if word != other:
            found.add((line, column, line, column + width, other))
        column += width
    return found


def check_apart(rel, edits):
    ordered = sorted(edits)
    for one, two in zip(ordered, ordered[1:]):
        if two[:2] < one[2:4]:
            raise SystemExit(f"{rel}: two edits overlap at line {two[0] + 1}")


class Server:
    """The project's language server over one copy."""

    def __init__(self, language, root, repo, work):
        self.language, self.root, self.opened = language, Path(root).resolve(), set()
        if language == "typescript":
            options = {"tsserver": {"path": str(ts_static.TYPESCRIPT / "lib" / "tsserver.js"),
                                    "useSyntaxServer": "never"},
                       "disableAutomaticTypingAcquisition": True,
                       # Rename an import too, and do not write `import { new as old }`.
                       "preferences": {"providePrefixAndSuffixTextForRename": False}}
            self.lsp = LanguageServer(["node", str(ts_static.SERVER / "lib" / "cli.mjs"), "--stdio"],
                                      self.root, {}, options=options)
            return
        workspace = Path(work) / "jdtls"
        run.remove(workspace)
        workspace.mkdir(parents=True)
        settings = java_static.jdt_settings(java_static.maven_settings(repo, work))
        self.lsp = LanguageServer(
            java_static.server_command(workspace), self.root, settings, configuration=settings,
            options={"settings": settings},
            workspace={"workspaceEdit": {"documentChanges": True, "resourceOperations": ["create", "rename", "delete"]},
                       "fileOperations": {"willRename": True}})
        self.lsp.wait_for(lambda m: m.get("method") == "language/status"
                          and m["params"].get("type") == "ServiceReady", 1800)

    def open(self, rel):
        if rel not in self.opened:
            self.opened.add(rel)
            self.lsp.open(self.root / rel, "java" if self.language == "java" else ts_static.language_of(rel))

    def rename(self, project, node, new):
        """The edits, or None if the server refuses."""
        rel, symbol = node.split("::")[0], project.symbols[node]
        if self.language == "typescript":  # it only knows the projects of the files that are open
            for file, found in project.words.items():
                if short(node) in found and Path(file).suffix in (".ts", ".tsx", ".mts", ".cts"):
                    self.open(file)
        self.open(rel)
        try:
            reply = self.lsp.request("textDocument/rename", {
                "textDocument": {"uri": (self.root / rel).as_uri()}, "newName": new,
                "position": {"line": symbol["line"] - 1, "character": symbol["col"]}})
        except LspError:
            return None
        edits = uri_edits(reply, self.root)
        return edits and {file: set().union(*(word_edits(read(self.root / file), e) for e in found))
                          for file, found in edits.items()}

    def tell(self, changes):
        """[(file or folder, 1 created | 2 changed | 3 deleted)]. The question makes it catch up."""
        self.lsp.notify("workspace/didChangeWatchedFiles", {
            "changes": [{"uri": (self.root / rel).as_uri(), "type": kind} for rel, kind in changes]})
        self.lsp.request("workspace/symbol", {"query": "cgb"})

    def move_file(self, old, new):
        """The edits for moving a Java file. The server gives none if the new folder is missing."""
        reply = self.lsp.request("workspace/willRenameFiles", {"files": [
            {"oldUri": (self.root / old).as_uri(), "newUri": (self.root / new).as_uri()}]})
        return uri_edits(reply, self.root)

    def close(self):
        self.lsp.close()


# --- rename -------------------------------------------------------------------

def leftover(project, name, edits):
    """A code file that still uses `name` after the edits, or None."""
    for rel, found in project.words.items():
        if name in found and (rel not in edits or name in words(apply_edits(read(project.root / rel), edits[rel]))):
            return rel
    return None


def donor_for(project, node, edits, rng, taken):
    """The name of an unrelated function in another file, not used in any file the rename edits."""
    path = node.split("::")[0]
    used = set().union(*(project.words.get(rel, set()) for rel in [path, *edits]))
    owner = lambda n: n.split("::")[1].split("(")[0].split(".")[0]  # noqa: E731  the outermost name
    related = project.family.get(owner(node), set())
    donors = []
    for name, ids in project.defined.items():
        other = next(iter(ids))
        symbol = project.symbols[other]
        if (len(ids) == 1 and IDENTIFIER.fullmatch(name) and name not in used and name not in taken
                and symbol["kind"] == ("method" if project.language == "java" else "function")
                and not symbol.get("constructs") and other.split("::")[0] != path and owner(other) not in related
                and not truth.is_test_file(other.split("::")[0], project.language)):
            donors.append(name)
    return rng.choice(sorted(donors)) if donors else None


def renamed(node, new):
    """The id with its last name replaced: `a.ts::f` or `A.java::A.f(int)`."""
    path, rest = node.split("::")
    qualified, bracket, parameters = rest.partition("(")
    owner, dot, _ = qualified.rpartition(".")
    return f"{path}::{owner}{dot}{new}{bracket}{parameters}"


def plan_rename(project, server, node, mutation, number, rng, taken):
    """{"old", "new", "edits"}, or a reason it cannot be done."""
    if reason := project.refusal(node):
        return reason
    new = f"{short(node)}_zq{number}"
    edits = server.rename(project, node, new)
    if not edits:
        return "the server refused the rename"
    if where := leftover(project, short(node), edits):
        return f"the old name is still used in: {where}"
    if mutation == "rename-collision":
        new = donor_for(project, node, edits, rng, taken)
        if not new:
            return "no unrelated name to take"
        edits = server.rename(project, node, new)
        if not edits:
            return "the server refused the rename"
    taken.add(new)
    return {"old": node, "new": renamed(node, new), "edits": edits}


def choose(project, symbols, rng, plan):
    """Up to PER_MUTATION changes from plan(node, number), and why the others were refused."""
    chosen, refused = [], {}
    order = sorted(symbols)
    rng.shuffle(order)
    for node in order:
        if len(chosen) == PER_MUTATION:
            break
        if any(node.startswith(c["old"] + ".") or c["old"].startswith(node + ".") for c in chosen):
            change = "nested in, or around, a chosen function"
        else:
            change = plan(node, len(chosen))
        if isinstance(change, dict):
            chosen.append(change)
        else:
            reason = change.split(":")[0]
            refused[reason] = refused.get(reason, 0) + 1
    return chosen, refused


# --- move, TypeScript ---------------------------------------------------------

def ts_moves(project, symbols, work):
    """{id: change, or the reason it cannot be moved}."""
    ids, out = Path(work) / "move-ids.json", Path(work) / "move-plans.json"
    pipeline.write_json(ids, sorted(symbols))
    subprocess.run(["node", str(HERE / "move_function.js"), str(ts_static.TYPESCRIPT), str(project.root),
                    str(ids), str(out)], check=True)
    plans = {}
    for node, plan in json.loads(out.read_text(encoding="utf-8")).items():
        path, name = node.split("::")
        plans[node] = plan["reason"] if "reason" in plan else {
            "old": node, "new": f"{plan['file']}::{name}", "create": {plan["file"]: plan["content"]},
            "edits": {path: {(*plan["start"], *plan["end"], plan["text"])}}}
    return plans


# --- move, Java ---------------------------------------------------------------

def java_moves(server, copy, symbols, rng, tests):
    """Move one class after another in `copy`, keeping a move only if the tests stay as they were.
    Returns the changes, the refusals, and the classes that compiled but broke a test.
    `tests()` gives the counts, or None if the copy does not compile."""
    by_file = {}
    for node in symbols:
        if "<init>" not in node:
            by_file.setdefault(node.split("::")[0], []).append(node)
    order = sorted(by_file)
    rng.shuffle(order)
    baseline, changes, refused, broke = tests(), [], {}, []

    def refuse(reason):
        refused[reason] = refused.get(reason, 0) + 1

    for old in order:
        if len(changes) == PER_MUTATION:
            break
        folder, _, name = old.rpartition("/")
        new = f"{folder}/moved/{name}"
        if not (copy / folder / "moved").exists():
            (copy / folder / "moved").mkdir()
            server.tell([(f"{folder}/moved", 1)])
        try:
            edits = server.move_file(old, new)
        except LspError:
            edits = None
        if not edits or not any(re.fullmatch(r"[\w.]+\.moved", e[4]) for e in edits.get(old, ())):
            refuse("the server did not move it")
            continue
        before = {rel: read(copy / rel) for rel in {*edits, old}}
        for rel, found in edits.items():
            write(copy / rel, apply_edits(before[rel], found))
        (copy / old).rename(copy / new)
        others = [(rel, 2) for rel in before if rel != old]
        server.tell([(old, 3), (new, 1), *others])
        found = tests()
        print(f"  move {name}: {found or 'does not compile'}", flush=True)
        if found == baseline:
            node = rng.choice(sorted(by_file[old]))
            changes.append({"old": node, "new": node.replace(old, new, 1), "file": [old, new]})
            continue
        (copy / new).unlink()
        for rel, text in before.items():
            write(copy / rel, text)
        server.tell([(new, 3), (old, 1), *others])
        if found:
            broke.append(old)
        else:
            refuse("the project does not compile after the move")
    return changes, refused, broke


# --- building and testing a copy ------------------------------------------------

class Copies:
    """The copies of one project: `<repo>-<mutation>`, with git, without installed packages."""

    def __init__(self, language, repo, clone, folder, work):
        self.language, self.repo, self.clone = language, repo, Path(clone)
        self.folder, self.work = Path(folder), Path(work)

    def path(self, mutation):
        name = f"{self.repo['name']}-{mutation}"
        return self.folder / run.MUTANT_FOLDERS.get(name, name)

    def root(self, mutation):
        """What the key covers: the copy, or one module of it (gson)."""
        return self.path(mutation) / self.repo.get("root", "")

    def clear(self, mutation):
        if self.language == "typescript":
            ts_runtime.unlink_packages(self.path(mutation))  # links into the clone: never followed
        run.remove(self.path(mutation))

    def build(self, mutation, changes, packages=True):
        """A fresh copy with the changes. New files are staged in its own git index, so tools that
        list files through git see them."""
        self.clear(mutation)
        shutil.copytree(self.clone, self.path(mutation), ignore=LEAVE_OUT)
        root, edits, created = self.root(mutation), {}, {}
        for change in changes:
            created.update(change.get("create", {}))
            for rel, found in change["edits"].items():
                edits.setdefault(rel, set()).update(found)
        for rel, found in edits.items():
            check_apart(rel, found)
            write(root / rel, apply_edits(read(root / rel), found))
        for rel, content in created.items():
            write(root / rel, content)
        self.stage(mutation, sorted(created))
        if packages and self.language == "typescript":
            ts_runtime.link_packages(self.clone, self.path(mutation))

    def stage(self, mutation, files):
        if files and (self.path(mutation) / ".git").exists():
            subprocess.run(["git", "-C", str(self.root(mutation)), "add", "-A", "-f", "--", *files],
                           check=True, capture_output=True)

    def tests(self, mutation):
        """Test counts, and for TypeScript the type errors. None if Java does not compile."""
        if self.language == "java":
            run.remove(self.root(mutation) / "target")  # a class file left behind could hide an error
            pom = self.path(mutation) / "pom.xml"
            before = read(pom)
            write(pom, before.replace(*WARNINGS_ARE_ERRORS))
            try:
                return java_runtime.count(java_runtime.run_tests(
                    self.root(mutation), offline=True,
                    options=NO_STYLE_CHECKS["java"],
                    left_out=java_runtime.NEEDS_DOCKER.get(self.repo["name"], ()))[0])
            except SystemExit:  # Maven ran no tests
                return None
            finally:
                write(pom, before)
        found, _ = ts_runtime.run_tests(self.path(mutation), self.work / f"report-{mutation}.json",
                                        ts_runtime.LEFT_OUT.get(self.repo["name"], []))
        return dict(ts_runtime.count(found), type_errors=self.type_errors(mutation))

    def tsc(self, mutation, *options):
        """The TypeScript compiler's output lines, for each of the project's configurations."""
        lines = []
        for config in TSCONFIGS.get(self.repo["name"], ("tsconfig.json",)):
            out = subprocess.run(["node", str(ts_static.TYPESCRIPT / "bin" / "tsc"), "-p", config, "--noEmit",
                                  "--pretty", "false", *NO_STYLE_CHECKS["typescript"], *options], cwd=self.path(mutation), capture_output=True,
                                 text=True, encoding="utf-8")
            lines += out.stdout.splitlines()
        return lines

    def type_errors(self, mutation):
        return sum("error TS" in line for line in self.tsc(mutation))

    def type_checked(self, mutation):
        """The files the compiler reads: a change anywhere else would not be checked by anything."""
        root = self.path(mutation).resolve()
        files = {Path(line).resolve() for line in self.tsc(mutation, "--listFilesOnly") if "error TS" not in line}
        return {f.relative_to(root).as_posix() for f in files if f.is_relative_to(root)}


# --- one project ----------------------------------------------------------------

def candidates(language, name):
    """Queried functions and methods outside tests, with at least one caller in the static key."""
    key = truth.load(name, language=language)[1]["static"]
    rows = [q for q in truth.read_jsonl(HERE / "queries" / f"{language}.jsonl") if q["repo"] == name]
    return sorted(q["symbol"] for q in rows if q["kind"] != "class" and "callers" in q["questions"]
                  and not truth.is_test_file(q["path"], language) and key.answer("callers", q["symbol"]))


def list_symbols(language, root, out):
    return (java_static if language == "java" else ts_static).list_symbols(Path(root), Path(out))


def queries(repo_name, listing, changes):
    """The callers question for every changed symbol, described as it now is."""
    symbols = {}
    for info in listing["files"].values():
        for s in info["symbols"]:
            symbols.setdefault(s["id"], []).append(s)
    rows = []
    for number, change in enumerate(changes):
        same = symbols.get(change["new"])
        if not same:
            raise SystemExit(f"{change['old']}: the copy has no {change['new']}")
        qualified, name = truth.names_of(change["new"])
        rows.append({"query_id": f"{repo_name}-{number:02}", "repo": repo_name, "symbol": change["new"],
                     "path": change["new"].split("::")[0], "qualname": qualified, "name": name,
                     "kind": same[0]["kind"], "line": same[0]["line"], "start": min(s["start"] for s in same),
                     "end": max(s["end"] for s in same), "questions": ["callers"]})
    return rows


def language_of(name):
    return next(lang for lang in ("typescript", "java") if name in pipeline.load_corpus(lang))


def copies_of(name):
    language = language_of(name)
    repo = pipeline.load_corpus(language)[name]
    return Copies(language, repo, pipeline.clone_dir(language, repo), pipeline.DATA / "mutants" / language,
                  pipeline.DATA / "work" / "mutants" / name)


def records_of(name):
    folder = truth.PROJECT / "results" / "track_a" / language_of(name) / "mutants"
    return {m: folder / f"{name}-{m}.json" for m in MUTATIONS}


def make(copies, mutation, project, symbols):
    """Choose the changes, take out what breaks the copy, and leave the finished copy on disk.
    Returns (changes, refusals, taken out, baseline, counts of the finished copy)."""
    rng = random.Random(f"{SEED}-{copies.repo['name']}-{mutation}")
    baseline = copies.baseline

    def check(subset):
        copies.build(mutation, subset)
        found = copies.tests(mutation)
        print(f"  {mutation}: {len(subset)} symbols, {found}", flush=True)
        if found != baseline and subset == changes:  # before halving: is it the changes at all?
            copies.build(mutation, [])
            if copies.tests(mutation) != baseline:
                raise SystemExit(f"{copies.path(mutation)}: the tests differ in this folder without any change")
        return found == baseline

    if mutation == "move" and copies.language == "java":
        copies.build(mutation, [])
        server = Server("java", copies.root(mutation), copies.repo, copies.work)
        try:
            changes, refused, broke = java_moves(server, copies.root(mutation), symbols, rng,
                                                 lambda: copies.tests(mutation))
        finally:
            server.close()
        for folder in copies.root(mutation).rglob("moved"):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        copies.stage(mutation, sorted(f for c in changes for f in c["file"]))
        return changes, refused, broke, copies.tests(mutation)

    if mutation == "move":
        plans = ts_moves(project, symbols, copies.work)
        changes, refused = choose(project, symbols, rng, lambda node, _: plans[node])
    else:
        taken = set()
        server = Server(copies.language, project.root, copies.repo, copies.work)
        try:
            changes, refused = choose(project, symbols, rng, lambda node, number: plan_rename(
                project, server, node, mutation, number, rng, taken))
        finally:
            server.close()
    print(f"{mutation}: {len(changes)} chosen, refused {refused}", flush=True)
    kept, broke = passing(changes, check)
    copies.build(mutation, kept)
    found = copies.tests(mutation)
    copies.build(mutation, kept, packages=False)  # without what the tests left behind
    return kept, refused, [c["old"] for c in broke], found


def run_one(repo, force):
    name = repo["name"]
    copies, records = copies_of(name), records_of(name)
    copies.work.mkdir(parents=True, exist_ok=True)
    todo = [m for m in MUTATIONS if force or not records[m].exists()]
    if not todo:
        print("already done (use -Force to redo)")
        return
    copies.build("original", [])
    copies.baseline = copies.tests("original")
    print(f"untouched copy: {copies.baseline}", flush=True)
    if not copies.baseline:
        raise SystemExit("the untouched copy does not compile")
    root = copies.root("original")
    project = Project(copies.language, root, list_symbols(copies.language, root, copies.work / "listing.json"))
    symbols = [s for s in candidates(copies.language, name) if s in project.symbols]
    if copies.language == "typescript":
        checked = copies.type_checked("original")
        unchecked = [s for s in symbols if s.split("::")[0] not in checked]
        symbols = [s for s in symbols if s not in unchecked]
        print(f"{len(unchecked)} symbols left out: in files the compiler does not read", flush=True)
    print(f"{len(symbols)} symbols to choose from", flush=True)

    for mutation in todo:
        kept, refused, broke, found = make(copies, mutation, project, symbols)
        record = {"repo": name, "commit": repo["commit"], "mutation": mutation, "seed": SEED,
                  "kept": len(kept) >= MINIMUM, "candidates": len(symbols), "refused": refused, "broke_tests": broke,
                  "tests_original": copies.baseline}
        if not record["kept"]:
            record["reason"] = f"only {len(kept)} symbols could be changed without breaking the copy"
        elif found != copies.baseline:
            record.update(kept=False, tests_mutant=found, reason="the finished copy's tests differ (flaky tests?)")
        else:
            listing = list_symbols(copies.language, copies.root(mutation), copies.work / f"listing-{mutation}.json")
            record.update(tests_mutant=found, queries=queries(name, listing, kept),
                          changes=[{k: c[k] for k in ("old", "new", "file") if k in c} for c in kept])
        pipeline.write_json(records[mutation], record)
        print(f"{mutation}: {'kept' if record['kept'] else 'DROPPED'}, {len(kept)} symbols, "
              f"{len(broke)} broke the copy", flush=True)


# --- is the mapped key right? -----------------------------------------------------

def check_key(name, mutation):
    """Extract the static key again, from the mutant, and compare it with the untouched project's
    key carried over to the new names."""
    import invariance
    copies, record = copies_of(name), json.loads(records_of(name)[mutation].read_text(encoding="utf-8"))
    if not record["kept"]:
        raise SystemExit("this mutant was dropped")
    root, out = copies.root(mutation), copies.work / f"key-{mutation}"
    if copies.language == "typescript":
        ts_runtime.link_packages(copies.clone, copies.path(mutation))
    try:
        (java_static if copies.language == "java" else ts_static).extract(root, out, copies.repo, out / "work")
    finally:
        if copies.language == "typescript":
            ts_runtime.unlink_packages(copies.path(mutation))
            run.remove(copies.path(mutation) / "node_modules")
    rename = invariance.renamer(record["changes"])
    edge = lambda e: (e["from"], e["to"], tuple(e["kinds"]))  # noqa: E731
    published = truth.read_jsonl(truth.data_dir(copies.language) / name / "static.jsonl.gz")
    mapped = {edge(e) for e in invariance.carried(published, rename)}
    again = {edge(e) for e in truth.read_jsonl(out / "static.jsonl")}
    record["key_check"] = {"edges": len(again), "only_mapped": sorted(mapped - again),
                           "only_extracted_again": sorted(again - mapped)}
    pipeline.write_json(records_of(name)[mutation], record)
    print(f"{name} {mutation}: {len(again)} edges; only in the mapped key {len(mapped - again)}, "
          f"only in the new one {len(again - mapped)}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["check"]:
        check_key(*sys.argv[2:4])
    else:
        chosen = ("typescript", "java")
        if "--lang" in sys.argv:
            at = sys.argv.index("--lang")
            chosen = (sys.argv[at + 1],)
            del sys.argv[at:at + 2]
        pipeline.drive(Path(__file__).resolve(), "mutate", run_one,
                       {name: repo for lang in chosen for name, repo in pipeline.load_corpus(lang).items()})
