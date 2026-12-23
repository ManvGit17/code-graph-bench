"""Mutant copies for the invariance check (plan, section 8). A heavy step, started by the user.

    track_a\\mutate.ps1 -Repo requests

For each repo three copies, each changing up to 20 functions or methods that have a caller:

    move              the function goes to a new module beside its own, and is imported back
    rename-unique     pyright's rename, to a name used nowhere
    rename-collision  pyright's rename, to the name of an unrelated function elsewhere

The copy's tests must give the same outcomes as the untouched copy's. A symbol that breaks them
is taken out (found by halving); a mutation left with fewer than MINIMUM symbols is dropped.
What was done is recorded in results/track_a/python/mutants/<repo>-<mutation>.json.
"""
import argparse
import ast
import builtins
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "adapters"), str(HERE.parent / "truth" / "python")]

import common  # noqa: E402
import runtime  # noqa: E402
import static  # noqa: E402
from lsp import LanguageServer  # noqa: E402

import truth  # noqa: E402

MUTATIONS = ("move", "rename-unique", "rename-collision")  # move first: it has the fewest candidates
PER_MUTATION, MINIMUM, SEED = 20, 5, 20261220
MUTANTS = common.DATA / "mutants" / "python"
RECORDS = truth.PROJECT / "results" / "track_a" / "python" / "mutants"
HARMLESS = {"overload", "staticmethod", "classmethod", "lru_cache", "contextmanager"}


# --- reading the repository ---------------------------------------------------

def read(path):
    return Path(path).read_bytes().decode("utf-8")


def write(path, text):
    Path(path).write_bytes(text.encode("utf-8"))


def names_in(source):
    """Every identifier and exact string of one file: where a name could still be referred to."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        for field in ("id", "attr", "name", "arg", "asname"):
            value = getattr(node, field, None)
            if isinstance(value, str):
                found.update(value.split("."))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and all(p.isidentifier() for p in node.value.split(".")):
            found.add(node.value.rsplit(".", 1)[-1])
    return found


class Repo:
    def __init__(self, root):
        self.root = Path(root)
        self.modules = common.index_repo(self.root)
        self.names = {}  # file -> names_in, .pyi stubs included
        for path in sorted(self.root.rglob("*.py*")):
            if path.suffix in (".py", ".pyi") and not common.SKIP_DIRS & set(path.parts):
                try:
                    self.names[path.relative_to(self.root).as_posix()] = names_in(read(path))
                except (SyntaxError, UnicodeDecodeError, ValueError):
                    continue
        self.defined = {}  # short name -> ids
        self.symbols, self.nodes = {}, {}
        for module in self.modules.values():
            for symbol in module.symbols:
                self.symbols.setdefault(symbol["id"], []).append(symbol)
                self.defined.setdefault(symbol["id"].split("::")[1].rsplit(".", 1)[-1], set()).add(symbol["id"])
            for node_id, node in module._functions:
                self.nodes.setdefault(node_id, []).append(node)

    def decorators(self, node_id):
        found = set()
        for node in self.nodes.get(node_id, ()):
            for d in node.decorator_list:
                d = d.func if isinstance(d, ast.Call) else d
                found.add(getattr(d, "attr", getattr(d, "id", "?")))
        return found

    def bases_are_local(self, path, class_name):
        """A method of a class with a library base may be called by the library under its name."""
        local = {i.split("::")[1] for i, s in self.symbols.items() if s[0]["kind"] == "class"}
        for node in ast.walk(ast.parse(read(self.root / path))):
            if isinstance(node, ast.ClassDef) and node.name == class_name:
                return all(getattr(b, "id", getattr(b, "attr", None)) in local | {"object"} for b in node.bases)
        return False

    def eligible(self, node_id):
        """Why this symbol can be renamed, or a reason it cannot."""
        path, qualified = node_id.split("::")
        name = qualified.rsplit(".", 1)[-1]
        if node_id not in self.symbols or self.symbols[node_id][0]["kind"] == "class":
            return "not a function or method"
        if truth.is_test_file(path) or path.startswith(("docs/", "examples/")):
            return "test, docs or example code"
        if name.startswith("__") and name.endswith("__"):
            return "a __x__ method"
        if len(self.defined[name]) > 1:
            return "its name is defined in more than one place"
        if self.decorators(node_id) - HARMLESS:
            return "decorated"
        if self.symbols[node_id][0]["kind"] == "method" and not self.bases_are_local(path, qualified.split(".")[-2]):
            return "its class has a base outside the repository"
        return ""


# --- rename -------------------------------------------------------------------

def offset(line, units):
    """LSP columns count UTF-16 units."""
    seen = 0
    for index, char in enumerate(line):
        if seen >= units:
            return index
        seen += len(char.encode("utf-16-le")) // 2
    return len(line)


def apply_edits(text, edits):
    """`edits`: (line, column, end line, end column, new text), 0-based."""
    lines = text.split("\n")
    for line, column, end_line, end_column, new in sorted(edits, reverse=True):
        head = lines[line][:offset(lines[line], column)]
        tail = lines[end_line][offset(lines[end_line], end_column):]
        lines[line:end_line + 1] = (head + new + tail).split("\n")
    return "\n".join(lines)


class Renamer:
    """pyright over a copy of the repository without the stubs that hide real code."""

    def __init__(self, root, work, python):
        self.mirror = Path(work).resolve()
        static.make_mirror(Path(root).resolve(), self.mirror)
        command = ["node", str(static.PYRIGHT / "langserver.index.js"), "--stdio"]
        self.server = LanguageServer(command, self.mirror, {"python": {"pythonPath": str(python)},
                                                            "python.analysis": {}})

    def edits(self, symbol, new_name):
        """file -> edits for renaming the definition(s) of one symbol."""
        path = self.mirror / symbol[0]["id"].split("::")[0]
        self.server.open(path)
        found = {}
        for definition in symbol:
            reply = self.server.request("textDocument/rename", {
                "textDocument": {"uri": path.as_uri()}, "newName": new_name,
                "position": {"line": definition["line"] - 1, "character": definition["col"]}}) or {}
            changes = dict(reply.get("changes", {}))
            for change in reply.get("documentChanges", []):
                changes[change["textDocument"]["uri"]] = change["edits"]
            for uri, edits in changes.items():
                file = static.uri_path(uri)
                if not file.is_relative_to(self.mirror):
                    return None
                at = found.setdefault(file.relative_to(self.mirror).as_posix(), set())
                at.update((e["range"]["start"]["line"], e["range"]["start"]["character"],
                           e["range"]["end"]["line"], e["range"]["end"]["character"], e["newText"])
                          for e in edits)
        return found

    def close(self):
        self.server.close()


def leftover(repo, name, edits):
    """A file that still refers to `name` after the edits, or None."""
    for path, names in repo.names.items():
        if name not in names:
            continue
        if path not in edits:
            return path
        if name in names_in(apply_edits(read(repo.root / path), edits[path])):
            return path
    return None


def donor_for(repo, node_id, edits, rng, taken):
    """A function name from another module that none of the edited files already uses."""
    path = node_id.split("::")[0]
    used = set().union(*(repo.names.get(p, set()) for p in [path, *edits]))
    donors = sorted(
        name for name, ids in repo.defined.items()
        if len(ids) == 1 and not name.startswith("__") and not name.startswith("test")
        and name not in used and name not in taken and not hasattr(builtins, name)
        and (other := next(iter(ids))).split("::")[0] != path
        and repo.symbols[other][0]["kind"] == "function" and not truth.is_test_file(other.split("::")[0]))
    return rng.choice(donors) if donors else None


def plan_rename(repo, renamer, node_id, mutation, number, rng, taken):
    """{"old", "new", "edits"} for one symbol, or a reason it cannot be done."""
    path, qualified = node_id.split("::")
    parent, _, name = qualified.rpartition(".")
    if mutation == "rename-unique":
        new = f"{name}_zq{number}"
        edits = renamer.edits(repo.symbols[node_id], new)
    else:
        probe = renamer.edits(repo.symbols[node_id], f"{name}_zq{number}")
        new = donor_for(repo, node_id, probe or {}, rng, taken)
        edits = renamer.edits(repo.symbols[node_id], new) if new else None
    if not edits:
        return "pyright gave no edits"
    if where := leftover(repo, name, edits):
        return f"pyright's rename leaves the old name in {where}"
    taken.add(new)
    return {"old": node_id, "new": f"{path}::{parent + '.' if parent else ''}{new}", "edits": edits}


# --- move ---------------------------------------------------------------------

def bound_names(node):
    """Names a function binds itself."""
    found = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
            found.add(child.id)
        elif isinstance(child, ast.arg):
            found.add(child.arg)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and child is not node:
            found.add(child.name)
        elif isinstance(child, ast.alias):
            found.add(child.asname or child.name.split(".")[0])
        elif isinstance(child, ast.ExceptHandler) and child.name:
            found.add(child.name)
    return found


def import_blocks(tree):
    """(names bound, statement) for top-level imports and `if TYPE_CHECKING:` blocks."""
    for node in tree.body:
        guarded = isinstance(node, ast.If) and "TYPE_CHECKING" in ast.dump(node.test)
        if isinstance(node, (ast.Import, ast.ImportFrom)) or guarded:
            names = {a.asname or a.name.split(".")[0] for n in ast.walk(node)
                     if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            yield names, node


def plan_move(repo, node_id):
    """{"old", "new", "edits", "create"} for one function, or a reason it cannot be done."""
    path, name = node_id.split("::")
    if "." in name or repo.symbols[node_id][0]["kind"] != "function":
        return "not a module-level function"
    folder, _, file = path.rpartition("/")
    if file == "__init__.py" or not (repo.root / folder / "__init__.py").exists():
        return "not a module of a package"
    if (repo.root / path).with_suffix(".pyi").exists():
        return "its module has a stub"
    if len(repo.symbols[node_id]) > 1:
        return "defined more than once"
    source = read(repo.root / path)
    tree = ast.parse(source)
    node = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == name), None)
    if node is None:
        return "defined inside a block"
    if any(isinstance(n, ast.Global) for n in ast.walk(node)):
        return "uses `global`"
    used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    needed = used - bound_names(node) - set(dir(builtins)) - {name}
    blocks = list(import_blocks(tree))
    for names, statement in blocks:  # `if typing.TYPE_CHECKING:` needs `typing` as well
        if names & needed and isinstance(statement, ast.If):
            needed |= {n.id for n in ast.walk(statement.test) if isinstance(n, ast.Name)}
    imports = [(names, statement) for names, statement in blocks if names & needed]
    if missing := needed - set().union(set(), *(names for names, _ in imports)):
        return f"uses other names of its module: {', '.join(sorted(missing)[:3])}"
    new_module = f"_moved_{name}"
    new_path = f"{folder}/{new_module}.py"
    if (repo.root / new_path).exists():
        return "the new module exists"
    lines = source.split("\n")
    start = min([node.lineno] + [d.lineno for d in node.decorator_list])
    head = ["from __future__ import annotations"] if any(
        isinstance(n, ast.ImportFrom) and n.module == "__future__" for n in tree.body) else []
    copied = ["\n".join(lines[s.lineno - 1:s.end_lineno]) for _, s in imports
              if not (isinstance(s, ast.ImportFrom) and s.module == "__future__")]
    content = "\n".join([*head, *copied, "", "", *lines[start - 1:node.end_lineno]]) + "\n"
    return {"old": node_id, "new": f"{new_path}::{name}", "create": {new_path: content},
            "edits": {path: {(start - 1, 0, node.end_lineno - 1, len(lines[node.end_lineno - 1].encode("utf-16-le")) // 2,
                              f"from .{new_module} import {name}")}}}


# --- building and testing a mutant ---------------------------------------------

def remove(path):
    import run  # the Windows-safe delete lives there
    run.remove(Path(path))


def build(root, target, changes):
    """A fresh copy of the repository with the changes applied; new files are staged in the
    copy's own git index, so tools that list files through git see them."""
    remove(target)
    shutil.copytree(root, target, ignore=shutil.ignore_patterns("__pycache__"))
    edits = {}
    for change in changes:
        for path, found in change["edits"].items():
            edits.setdefault(path, set()).update(found)
    for path, found in edits.items():
        write(target / path, apply_edits(read(target / path), found))
    for change in changes:
        for path, content in change.get("create", {}).items():
            write(target / path, content)
            if (target / ".git").exists():
                subprocess.run(["git", "-C", str(target), "add", "--", path], check=True, capture_output=True)


def packages(root):
    base = root / "src" if (root / "src").is_dir() else root
    return base, [p.parent.name for p in sorted(base.glob("*/__init__.py")) if p.parent.name != "tests"]


def outcomes(copy, python, args, work):
    """Test outcomes of one copy. The environment has the original clone installed, so the copy
    goes first on the path, and that is checked."""
    base, names = packages(copy)
    os.environ["PYTHONPATH"] = str(base)
    try:
        for name in names:
            found = subprocess.run([str(python), "-c", f"import {name}; print({name}.__file__)"], cwd=work,
                                   capture_output=True, text=True, check=True).stdout.strip()
            if not Path(found).resolve().is_relative_to(Path(copy).resolve()):
                raise SystemExit(f"tests would import {found}, not the copy in {copy}")
        return runtime.run_tests(copy, python, work, args, traced=False)
    finally:
        del os.environ["PYTHONPATH"]


def passing(changes, check):
    """The changes that keep the tests as they were, found by halving: (kept, taken out)."""
    if not changes or check(changes):
        return changes, []
    if len(changes) == 1:
        return [], changes
    half = len(changes) // 2
    first, out_first = passing(changes[:half], check)
    second, out_second = passing(changes[half:], check)
    kept, out = first + second, out_first + out_second
    if first and second and not check(kept):  # they only fail together: keep the first half
        kept, out = first, out + second
    return kept, out


# --- one repository -------------------------------------------------------------

def candidates(repo_name, key):
    """Queried functions and methods with at least one caller in the static key."""
    rows = [q for q in truth.read_jsonl(HERE / "queries" / "python.jsonl") if q["repo"] == repo_name]
    return sorted(q["symbol"] for q in rows if q["kind"] != "class"
                  and "callers" in q["questions"] and key.answer("callers", q["symbol"]))


def choose(repo, renamer, symbols, mutation, rng, used, taken):
    """Up to PER_MUTATION changes, and why the others looked at were refused."""
    chosen, refused = [], {}
    order = [s for s in symbols if s not in used]
    rng.shuffle(order)
    for node_id in order:
        if len(chosen) == PER_MUTATION:
            break
        reason = repo.eligible(node_id)
        if any(node_id.startswith(u + ".") or u.startswith(node_id + ".") for u in used):
            reason = "nested in, or around, a chosen function"  # one change would rename the other
        if not reason:
            change = plan_move(repo, node_id) if mutation == "move" else plan_rename(
                repo, renamer, node_id, mutation, len(used), rng, taken)
            if isinstance(change, dict):
                chosen.append(change)
                used.add(node_id)
                continue
            reason = change
        refused[reason.split(":")[0].split(" in ")[0]] = refused.get(reason.split(":")[0].split(" in ")[0], 0) + 1
    return chosen, refused


def queries(repo_name, mutant_root, changes):
    """The callers question for every changed symbol, described as it now is."""
    modules = common.index_repo(mutant_root)
    rows = []
    for number, change in enumerate(changes):
        path, qualified = change["new"].split("::")
        same = [s for s in modules[path].symbols if s["id"] == change["new"]]
        if not same:
            raise SystemExit(f"{change['old']}: the copy has no {change['new']}")
        rows.append({"query_id": f"{repo_name}-{number:02}", "repo": repo_name, "symbol": change["new"],
                     "path": path, "qualname": qualified, "name": qualified.rsplit(".", 1)[-1],
                     "kind": same[0]["kind"], "line": same[0]["line"], "start": min(s["start"] for s in same),
                     "end": max(s["end"] for s in same), "questions": ["callers"]})
    return rows


def run_one(repo, force):
    name = repo["name"]
    records = {m: RECORDS / f"{name}-{m}.json" for m in MUTATIONS}
    if not force and all(f.exists() for f in records.values()):
        print("already done (use -Force to redo)")
        return
    root = common.clone_dir(repo)
    python = common.venv_python(common.VENV_DIR / common.repo_key(repo))
    work = MUTANTS / f"{name}-work"
    work.mkdir(parents=True, exist_ok=True)
    args = repo.get("test_args", [])

    untouched = MUTANTS / f"{name}-original"
    build(root, untouched, [])
    baseline = outcomes(untouched, python, args, work)
    print(f"untouched copy: {runtime.count(baseline)}")

    info = Repo(root)
    symbols = candidates(name, truth.load(name)[1]["static"])
    renamer = Renamer(root, work / "mirror", python)
    used, taken, planned = set(), set(), {}
    try:
        for mutation in MUTATIONS:
            planned[mutation] = choose(info, renamer, symbols, mutation,
                                       random.Random(f"{SEED}-{name}-{mutation}"), used, taken)
    finally:
        renamer.close()

    RECORDS.mkdir(parents=True, exist_ok=True)
    for mutation, (changes, refused) in planned.items():
        target = MUTANTS / f"{name}-{mutation}"

        def check(subset):
            build(root, target, subset)
            found = outcomes(target, python, args, work)
            print(f"  {mutation}: {len(subset)} symbols, {runtime.count(found)}")
            return runtime.count(found) == runtime.count(baseline)

        kept, broke = passing(changes, check)
        record = {"repo": name, "commit": repo["commit"], "mutation": mutation, "seed": SEED,
                  "kept": len(kept) >= MINIMUM, "tests_original": runtime.count(baseline),
                  "refused": refused, "broke_tests": [c["old"] for c in broke]}
        if record["kept"]:
            build(root, target, kept)
            found = outcomes(target, python, args, work)
            record.update(tests_mutant=runtime.count(found),
                          changes=[{"old": c["old"], "new": c["new"]} for c in kept],
                          queries=queries(name, target, kept))
            if record["tests_mutant"] != record["tests_original"]:
                record.update(kept=False, reason="the final copy's tests differ (flaky tests?)")
        else:
            record["reason"] = f"only {len(kept)} symbols could be changed without breaking tests"
        common.write_json(records[mutation], record)
        print(f"{mutation}: {'kept' if record['kept'] else 'DROPPED'}, {len(kept)} symbols, "
              f"{len(broke)} broke tests")


if __name__ == "__main__":
    common.drive(Path(__file__).resolve(), "mutate", run_one)
