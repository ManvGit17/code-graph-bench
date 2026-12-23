"""Static truth: call edges that pyright can prove. Rules in docs/truth-python.md.

Calls inside function bodies come from pyright's call hierarchy. Calls outside them (module
level, class bodies, decorators) are not reported there, so each is resolved with
"go to definition". The list of functions and classes comes from `ast`, not from pyright.
"""
import json
import random
import shutil
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

import common
from lsp import LanguageServer

PYRIGHT = common.DATA / "tools" / "pyright" / "1.1.414" / "node_modules" / "pyright"
SCRIPTS = [Path(__file__), Path(common.__file__), Path(__file__).parents[1] / "shared" / "lsp.py"]


def make_mirror(root, mirror):
    """Copy the repo and drop stubs that hide real code (`x.pyi` beside `x.py`): otherwise
    pyright points calls at the stub, which is not a node. attrs ships such stubs."""
    shutil.rmtree(mirror, ignore_errors=True)
    shutil.copytree(root, mirror, ignore=shutil.ignore_patterns(*common.SKIP_DIRS))
    removed = []
    for stub in sorted(mirror.rglob("*.pyi")):
        if stub.with_suffix(".py").exists():
            removed.append(stub.relative_to(mirror).as_posix())
            stub.unlink()
    config = {"include": ["."], "extraPaths": ["src"] if (mirror / "src").is_dir() else []}
    # pyrightconfig.json overrides the repo's own [tool.pyright], so all repos get the same settings.
    (mirror / "pyrightconfig.json").write_text(json.dumps(config), encoding="utf-8")
    return removed


def uri_path(uri):
    return Path(url2pathname(unquote(urlparse(uri).path))).resolve()


class Extractor:
    def __init__(self, root, mirror, python):
        self.root, self.mirror = Path(root).resolve(), Path(mirror).resolve()
        self.modules = common.index_repo(self.mirror)
        self.by_path = {m.path.resolve(): m for m in self.modules.values()}
        self.by_name_line = {(m.rel, s["line"]): s
                             for m in self.modules.values() for s in m.symbols}
        self.edges = {}
        self.outside = set()     # call targets outside the repo
        self.unmapped = set()    # in the repo, but not a function or class (e.g. a variable)
        self.leaked = set()      # resolved into the original clone instead of the mirror
        command = ["node", str(PYRIGHT / "langserver.index.js"), "--stdio"]
        settings = {"python": {"pythonPath": str(python)}, "python.analysis": {}}
        self.server = LanguageServer(command, self.mirror, settings)

    def definition(self, module, line, col):
        """(uri, line) of where the name at this position is defined."""
        found = self.server.request("textDocument/definition", {
            "textDocument": {"uri": module.path.as_uri()},
            "position": {"line": line - 1, "character": col}}) or []
        for loc in found if isinstance(found, list) else [found]:
            rng = loc.get("range") or loc.get("targetSelectionRange")
            yield loc.get("uri") or loc.get("targetUri"), rng["start"]["line"] + 1

    def target(self, uri, line, followed=()):
        """A definition location -> the symbol it is, or None.

        A plain alias (`s = attributes = attrs`) is followed to what it names."""
        path = uri_path(uri)
        module = self.by_path.get(path)
        if module is None:
            if path.is_relative_to(self.root):
                self.leaked.add((path.as_posix(), line))
            (self.unmapped if path.is_relative_to(self.mirror) else self.outside).add((uri, line))
            return None
        symbol = self.by_name_line.get((module.rel, line))
        if symbol is None and line in module.aliases and (module.rel, line) not in followed:
            for next_uri, next_line in self.definition(module, *module.aliases[line]):
                symbol = self.target(next_uri, next_line, (*followed, (module.rel, line)))
                if symbol:
                    return symbol
        if symbol is None:
            self.unmapped.add((uri, line))
        return symbol

    def add(self, caller, symbol, module, line):
        kinds = {"ctor"} if symbol["kind"] == "class" else set()
        if line in module.decorator_lines:
            kinds.add("decorator")
        if caller == module.module_id:
            kinds.add("module")
        edge = self.edges.setdefault((caller, symbol["id"]), {"kinds": set(), "lines": set()})
        edge["kinds"] |= kinds or {"call"}
        edge["lines"].add(line)

    def hierarchy(self, module, symbol, direction):
        position = {"line": symbol["line"] - 1, "character": symbol["col"]}
        items = self.server.request("textDocument/prepareCallHierarchy", {
            "textDocument": {"uri": module.path.as_uri()}, "position": position}) or []
        for item in items:
            yield from self.server.request(f"callHierarchy/{direction}Calls", {"item": item}) or []

    def outgoing(self, module, symbol):
        for call in self.hierarchy(module, symbol, "outgoing"):
            to = call["to"]
            found = self.target(to["uri"], to["selectionRange"]["start"]["line"] + 1)
            if found is None:
                continue
            for where in call["fromRanges"]:
                line = where["start"]["line"] + 1
                # pyright also lists calls of nested functions; the call site says whose it is.
                caller = module.enclosing_function(line)
                if caller:
                    self.add(caller, found, module, line)

    def definitions(self, module, aliases):
        # The call hierarchy says nothing about a call through an alias, so ask about those too.
        through_alias = [(line, col, caller) for name, line, col, caller in module.body_calls
                         if name in aliases]
        for line, col, caller in module.scope_sites + through_alias:
            for uri, target_line in list(self.definition(module, line, col)):
                symbol = self.target(uri, target_line)
                if symbol:
                    self.add(caller, symbol, module, line)

    def consistency(self, fraction, seed):
        """Ask the reverse question (incomingCalls) for a random sample and compare."""
        everything = [(m, s) for m in self.modules.values() for s in m.symbols]
        sample = random.Random(seed).sample(everything, round(len(everything) * fraction))
        only_in, only_out = [], []
        for module, symbol in sample:
            incoming = set()
            for call in self.hierarchy(module, symbol, "incoming"):
                source = self.by_path.get(uri_path(call["from"]["uri"]))
                for where in call["fromRanges"] if source else []:
                    caller = source.enclosing_function(where["start"]["line"] + 1)
                    if caller:
                        incoming.add(caller)
            outgoing = {a for a, b in self.edges
                        if b == symbol["id"] and not a.endswith("::<module>")}
            only_in += [[a, symbol["id"]] for a in sorted(incoming - outgoing)]
            only_out += [[a, symbol["id"]] for a in sorted(outgoing - incoming)]
        return {"symbols_checked": len(sample), "only_in_incoming": only_in,
                "only_in_outgoing": only_out}

    def run(self):
        try:
            modules = [self.modules[k] for k in sorted(self.modules)]
            for module in modules:
                self.server.open(module.path)  # all first: following an alias asks other files
            aliases = set().union(*(m.alias_names for m in modules))
            for module in modules:
                for symbol in module.symbols:
                    self.outgoing(module, symbol)
                self.definitions(module, aliases)
            check = self.consistency(0.10, seed=1)
        finally:
            self.server.close()
        edges = [{"from": a, "to": b, "kinds": sorted(e["kinds"]), "lines": sorted(e["lines"])}
                 for (a, b), e in sorted(self.edges.items())]
        symbols = {}  # one row per id: overloads and property setters share a name
        for module in modules:
            for s in module.symbols:
                symbols.setdefault(s["id"], {"id": s["id"], "kind": s["kind"],
                                             "line": s["line"], "end": s["end"]})
        return [symbols[k] for k in sorted(symbols)], edges, check


def extract(root, python, out_dir, repo, mirror):
    """Write symbols.jsonl, static.jsonl and meta_static.json into out_dir."""
    run = common.Run(repo, root, python, SCRIPTS)
    removed = make_mirror(Path(root), Path(mirror))
    extractor = Extractor(root, mirror, python)
    symbols, edges, check = extractor.run()
    if extractor.leaked:
        raise SystemExit(f"calls resolved into the original clone: {sorted(extractor.leaked)[:5]}")
    if not edges:
        raise SystemExit("no edges at all: the language server did not answer usefully")
    common.write_jsonl(out_dir / "symbols.jsonl", symbols)
    common.write_jsonl(out_dir / "static.jsonl", edges)
    by_kind = {}
    for edge in edges:
        for kind in edge["kinds"]:
            by_kind[kind] = by_kind.get(kind, 0) + 1
    meta = run.finish(
        pyright_version=json.loads((PYRIGHT / "package.json").read_text())["version"],
        stubs_removed=removed,
        consistency=check,
        counts={
            "symbols": len(symbols), "edges": len(edges), "edges_by_kind": by_kind,
            "targets_outside_repo": len(extractor.outside),
            "targets_not_a_symbol": len(extractor.unmapped),
            "unparsable_files": sorted(m.rel for m in extractor.modules.values() if m.error),
        })
    common.write_json(out_dir / "meta_static.json", meta)
    print(f"{meta['counts']['symbols']} symbols, {meta['counts']['edges']} edges, "
          f"{meta['wall_seconds']}s, peak {meta['peak_memory_mb']} MB")
    print(f"incoming/outgoing check on {check['symbols_checked']} symbols: "
          f"{len(check['only_in_incoming'])} only incoming, {len(check['only_in_outgoing'])} only outgoing")


def run_one(repo, force):
    out = common.TRUTH_DIR / repo["name"]
    files = [out / n for n in ("symbols.jsonl", "static.jsonl", "meta_static.json")]
    if not force and all(f.exists() for f in files):
        if json.loads(files[2].read_text(encoding="utf-8"))["commit"] == repo["commit"]:
            print("already done (use -Force to redo)")
            return
    key = common.repo_key(repo)
    extract(common.clone_dir(repo), common.venv_python(common.VENV_DIR / key), out, repo,
            common.DATA / "work" / "truth-static" / key)
    common.publish(repo["name"], files)


if __name__ == "__main__":
    common.drive(Path(__file__).resolve(), "static", run_one)
