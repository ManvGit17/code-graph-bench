"""Shared by static and runtime truth: node ids, the symbol index, and run metadata.

The edge rules are written down in docs/truth-python.md.
"""
import ast
import hashlib
import json
import os
import subprocess
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared"))
import pipeline  # noqa: E402
from pipeline import (DATA, PROJECT, MemoryMeter, busiest_processes, now,  # noqa: E402,F401
                      read_jsonl, sha256_file, write_json, write_jsonl)

CORPUS_DIR = DATA / "corpus" / "python"
VENV_DIR = DATA / "venvs"
TRUTH_DIR = DATA / "truth" / "python"
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".tox", "build", "dist"}


# --- corpus ---------------------------------------------------------------

def load_corpus():
    with open(PROJECT / "corpus" / "python.toml", "rb") as f:
        return {r["name"]: r for r in tomllib.load(f)["repo"]}


def repo_key(repo):
    return f"{repo['name']}@{repo['commit'][:12]}"


def clone_dir(repo):
    return CORPUS_DIR / repo_key(repo)


def venv_python(venv):
    return Path(venv) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


# --- node ids ---------------------------------------------------------------

def node_id(rel_path, qualname):
    """`<path>::<name>`. `f.<locals>.g` becomes `f.g`; lambdas and comprehensions fold
    into the named function around them."""
    parts = []
    for part in qualname.split("."):
        if part == "<locals>":
            continue
        if part.startswith("<"):  # <lambda>, <genexpr>, <listcomp>, <module>
            break
        parts.append(part)
    return f"{rel_path}::{'.'.join(parts) or '<module>'}"


def python_files(root):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name.endswith(".py"):
                yield Path(dirpath, name)


class Module:
    """One file, indexed with Python's own ast module.

    symbols: every function, method and class.
    scope_sites: call sites that pyright's call hierarchy does not report, because they are
    not inside a function body (module level, class bodies, decorators, default values)."""

    def __init__(self, root, path):
        self.path = Path(path)
        self.rel = self.path.relative_to(root).as_posix()
        self.module_id = f"{self.rel}::<module>"
        self.symbols = []      # dicts: id, kind, line, col, body, start, end
        self.scope_sites = []  # (line, col, caller id); line 1-based, col in UTF-16 units
        self.decorator_lines = set()
        self.aliases = {}      # line of `a = b = c.d` -> (line, col) of the name on the right
        self.alias_names = set()  # the names such lines define
        self.body_calls = []   # (called name, line, col, caller id) inside function bodies
        self.lines = []
        self._functions = []   # (id, ast node)
        source = self.path.read_bytes()
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            self.error = True
            return
        self.error = False
        self.lines = source.decode("utf-8-sig", errors="replace").split("\n")
        self._visit(tree, "", False, self.module_id, False)
        self._redefined()
        self._find_aliases(tree)

    def _find_aliases(self, tree):
        for node in ast.walk(tree):
            if (isinstance(node, ast.Assign) and isinstance(node.value, (ast.Name, ast.Attribute))
                    and all(isinstance(t, ast.Name) for t in node.targets)):
                value = node.value
                if isinstance(value, ast.Name):
                    line, col = value.lineno, value.col_offset
                else:
                    line = value.end_lineno
                    col = value.end_col_offset - len(value.attr.encode("utf-8"))
                self.aliases[node.lineno] = (line, self._column(line, col))
                self.alias_names.update(t.id for t in node.targets)

    def _redefined(self):
        """Two functions with one name (property getter and setter, `if`/`else` versions):
        the call hierarchy answers for only one, so resolve their calls one by one too."""
        ids = [symbol_id for symbol_id, _ in self._functions]
        for symbol_id, node in self._functions:
            if ids.count(symbol_id) > 1:
                for statement in node.body:
                    for call in (n for n in ast.walk(statement) if isinstance(n, ast.Call)):
                        self._site(call.func, self.enclosing_function(call.lineno) or symbol_id)

    def _column(self, line, byte_col):
        """ast counts UTF-8 bytes, LSP counts UTF-16 units."""
        head = self.lines[line - 1].encode("utf-8")[:byte_col].decode("utf-8", errors="replace")
        return len(head.encode("utf-16-le")) // 2

    def _site(self, expr, scope, sites=None):
        """Remember where the called name is, if `expr` is a name or an attribute."""
        if isinstance(expr, ast.Name):
            line, col = expr.lineno, expr.col_offset
        elif isinstance(expr, ast.Attribute):
            line, col = expr.end_lineno, expr.end_col_offset - len(expr.attr.encode("utf-8"))
        else:
            return
        column = self._column(line, col)
        if sites is None:
            self.scope_sites.append((line, column, scope))
        else:
            name = expr.id if isinstance(expr, ast.Name) else expr.attr
            sites.append((name, line, column, scope))

    def _visit(self, node, prefix, in_class, scope, in_function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            self._definition(node, prefix, in_class, scope, in_function)
            return
        if isinstance(node, ast.Call):
            self._site(node.func, scope, self.body_calls if in_function else None)
        for child in ast.iter_child_nodes(node):
            self._visit(child, prefix, in_class, scope, in_function)

    def _definition(self, node, prefix, in_class, scope, in_function):
        is_class = isinstance(node, ast.ClassDef)
        qualname = prefix + node.name
        symbol_id = f"{self.rel}::{qualname}"
        line = node.lineno  # the `def`/`class` line
        text = self.lines[line - 1]
        keyword = "class " if is_class else "def "
        col = text.index(node.name, text.index(keyword) + len(keyword))
        self.symbols.append({
            "id": symbol_id,
            "kind": "class" if is_class else "method" if in_class else "function",
            "line": line,
            "col": len(text[:col].encode("utf-16-le")) // 2,
            "body": node.body[0].lineno,
            "start": min([line] + [d.lineno for d in node.decorator_list]),
            "end": node.end_lineno,
        })
        if not is_class:
            self._functions.append((symbol_id, node))
        # Decorators are applied by the surrounding scope, not by the thing they decorate.
        for dec in node.decorator_list:
            self.decorator_lines.update(range(dec.lineno, dec.end_lineno + 1))
            if not isinstance(dec, ast.Call):
                self._site(dec, scope)
            for call in (n for n in ast.walk(dec) if isinstance(n, ast.Call)):
                self._site(call.func, scope)
        body = {id(n) for n in node.body}
        decorators = {id(n) for n in node.decorator_list}
        for child in ast.iter_child_nodes(node):
            if id(child) in decorators:
                continue
            if id(child) not in body:  # base classes, default values
                self._visit(child, prefix, in_class, scope, in_function)
            elif is_class:  # a class body is not a caller of its own
                self._visit(child, qualname + ".", True, scope, in_function)
            else:
                self._visit(child, qualname + ".", False, symbol_id, True)

    def enclosing_function(self, line):
        """Id of the innermost function whose body holds `line`, or None."""
        best = None
        for s in self.symbols:
            if s["kind"] != "class" and s["body"] <= line <= s["end"]:
                if best is None or s["line"] > best["line"]:
                    best = s
        return best["id"] if best else None


def index_repo(root):
    return {m.rel: m for m in (Module(root, p) for p in python_files(root))}


# --- hashes -----------------------------------------------------------------

def tree_hash(root):
    """Hash of the .py and .pyi files, so a line-ending change or an edit shows up."""
    h = hashlib.sha256()
    files = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        files += [Path(dirpath, n) for n in names if n.endswith((".py", ".pyi"))]
    for path in sorted(files, key=lambda p: p.relative_to(root).as_posix()):
        h.update(f"{path.relative_to(root).as_posix()}\0{sha256_file(path)}\n".encode())
    return h.hexdigest()


# --- run metadata -----------------------------------------------------------

class Run:
    """Collects what §7 of the plan asks to be recorded with every truth file."""

    def __init__(self, repo, root, python, scripts):
        self.meter = MemoryMeter()
        self.clock = time.monotonic()
        freeze = subprocess.run(
            [str(python), "-c",
             "from importlib.metadata import distributions as d;"
             "print('\\n'.join(sorted({f\"{x.metadata['Name']}=={x.version}\" for x in d()})))"],
            capture_output=True, text=True, check=True).stdout
        version = subprocess.run([str(python), "-c", "import platform;print(platform.python_version())"],
                                 capture_output=True, text=True, check=True).stdout.strip()
        self.info = {
            "repo_url": repo.get("url"),
            "commit": repo.get("commit"),
            "files_sha256": tree_hash(root),
            "python_version": version,
            "pip_freeze_sha256": hashlib.sha256(freeze.encode()).hexdigest(),
            "scripts_sha256": {p.name: sha256_file(p) for p in scripts},
            "command": [sys.executable, *sys.argv],
            "started": now(),
            "other_processes": busiest_processes(),
        }

    def finish(self, **extra):
        self.info.update(extra, finished=now(),
                         wall_seconds=round(time.monotonic() - self.clock, 1),
                         peak_memory_mb=self.meter.peak_mb())
        return self.info


# --- command line shared by the heavy steps ---------------------------------

def publish(name, files):
    pipeline.publish("python", name, files)


def drive(script, step, run_one):
    pipeline.drive(script, step, run_one, load_corpus())
