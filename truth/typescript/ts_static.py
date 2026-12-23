"""TypeScript static truth: call edges the TypeScript language server can prove.
Rules in docs/truth-typescript.md.

The list of symbols and call sites comes from the compiler API (list_symbols.js). Each call
site is then resolved with "go to definition" on typescript-language-server.
"""
import hashlib
import json
import random
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "shared"))

import pipeline  # noqa: E402
from lsp import LanguageServer  # noqa: E402

TS_VERSION = "5.9.3"
MODULES = pipeline.DATA / "tools" / "typescript" / TS_VERSION / "node_modules"
TYPESCRIPT = MODULES / "typescript"
SERVER = MODULES / "typescript-language-server"
CORPUS_DIR = pipeline.DATA / "corpus" / "typescript"
TRUTH_DIR = pipeline.DATA / "truth" / "typescript"
LOCKFILES = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb")
SCRIPTS = [Path(__file__), HERE / "list_symbols.js",
           HERE.parent / "shared" / "lsp.py", HERE.parent / "shared" / "pipeline.py"]


def list_symbols(root, out_file):
    out_file.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["node", str(HERE / "list_symbols.js"), str(TYPESCRIPT), str(root), str(out_file)],
                   check=True)
    return json.loads(out_file.read_text(encoding="utf-8"))


def uri_path(uri):
    return Path(url2pathname(unquote(urlparse(uri).path))).resolve()


def language_of(rel):
    return "typescriptreact" if rel.endswith(".tsx") else "typescript"


class Extractor:
    def __init__(self, root, listing):
        self.root = Path(root).resolve()
        self.files = listing["files"]
        self.by_position, self.by_line, self.constructed = {}, {}, {}
        self.sites, self.aliases = {}, {}
        for rel, info in self.files.items():
            for s in info["symbols"]:
                self.by_position[rel, s["line"], s["col"]] = s
                self.by_line.setdefault((rel, s["line"]), []).append(s)
            for site in info["sites"]:
                self.sites[rel, site["line"], site["col"]] = site
            for a in info["aliases"]:
                self.aliases[rel, a["line"]] = (a["to_line"], a["to_col"])
        classes = {s["id"]: s for i in self.files.values() for s in i["symbols"] if s["kind"] == "class"}
        for info in self.files.values():
            for s in info["symbols"]:
                if s.get("constructs"):
                    owner = classes.get(s["id"].rsplit(".", 1)[0])
                    if owner:
                        self.constructed[s["id"]] = owner
        self.edges = {}
        self.outside = set()   # targets outside the repo (libraries, node_modules)
        self.unmapped = set()  # in the repo, but not a function or class (e.g. a variable)
        self.no_answer = 0     # call sites the server could not resolve at all
        command = ["node", str(SERVER / "lib" / "cli.mjs"), "--stdio"]
        # The pinned TypeScript, never a copy the repo brought in its own node_modules.
        # No syntax-only server: by default it answers while a project is still loading, without
        # types, so the key would depend on timing. Requests now wait for the loaded project.
        options = {"tsserver": {"path": str(TYPESCRIPT / "lib" / "tsserver.js"),
                                "useSyntaxServer": "never"},
                   "disableAutomaticTypingAcquisition": True}
        self.server = LanguageServer(command, self.root, {}, options=options)

    def definition(self, rel, line, col):
        """(uri, line, col) of each place the name at this position is defined."""
        found = self.server.request("textDocument/definition", {
            "textDocument": {"uri": (self.root / rel).as_uri()},
            "position": {"line": line - 1, "character": col}}) or []
        for loc in found if isinstance(found, list) else [found]:
            rng = loc.get("targetSelectionRange") or loc.get("range")
            yield (loc.get("uri") or loc.get("targetUri"),
                   rng["start"]["line"] + 1, rng["start"]["character"])

    def relative(self, uri):
        """The repo file a location is in, or None if it is outside the repo."""
        path = uri_path(uri)
        if not path.is_relative_to(self.root):
            return None
        rel = path.relative_to(self.root).as_posix()
        return rel if rel in self.files else None

    def target(self, uri, line, col, followed=()):
        """A definition location -> the symbol it is, or None. `const s = attrs` is followed."""
        rel = self.relative(uri)
        if rel is None:
            self.outside.add((uri, line))
            return None
        symbol = self.by_position.get((rel, line, col))
        if symbol is None and len(self.by_line.get((rel, line), [])) == 1:
            symbol = self.by_line[rel, line][0]
        if symbol is None and (rel, line) in self.aliases and (rel, line) not in followed:
            for where in list(self.definition(rel, *self.aliases[rel, line])):
                symbol = self.target(*where, followed=(*followed, (rel, line)))
                if symbol:
                    return symbol
        if symbol is None:
            self.unmapped.add((uri, line))
        return symbol

    def resolve(self, rel, site):
        found = list(self.definition(rel, site["line"], site["col"]))
        if not found:
            self.no_answer += 1
        for where in found:
            symbol = self.target(*where)
            if symbol:
                self.add(site, symbol)

    def add(self, site, symbol):
        kind = site["kind"]
        if kind == "property":
            if not symbol.get("accessor"):
                return  # a method passed around without being called is not an edge
            kinds = {"property"}
        elif kind == "super":
            if not symbol.get("constructs"):
                return  # the base class has no constructor of its own
            kinds = {"call"}
        else:
            if kind == "ctor":  # `new C()` points at the class, not at its constructor
                symbol = self.constructed.get(symbol["id"], symbol)
            kinds = {"ctor"} if symbol["kind"] == "class" else set()
            if kind in ("decorator", "jsx"):
                kinds.add(kind)
        caller = site["caller"]
        if caller.endswith("::<module>"):
            kinds.add("module")
        edge = self.edges.setdefault((caller, symbol["id"]), {"kinds": set(), "lines": set()})
        edge["kinds"] |= kinds or {"call"}
        edge["lines"].add(site["line"])

    def incoming(self, rel, symbol):
        """Callers according to the server's own reverse query, kept to our call sites."""
        items = self.server.request("textDocument/prepareCallHierarchy", {
            "textDocument": {"uri": (self.root / rel).as_uri()},
            "position": {"line": symbol["line"] - 1, "character": symbol["col"]}}) or []
        callers = set()
        for item in items:
            for call in self.server.request("callHierarchy/incomingCalls", {"item": item}) or []:
                source = self.relative(call["from"]["uri"])
                for where in call["fromRanges"] if source else []:
                    start = where["start"]
                    site = self.sites.get((source, start["line"] + 1, start["character"]))
                    if site and not site["caller"].endswith("::<module>"):
                        callers.add(site["caller"])
        return callers

    def consistency(self, fraction, seed):
        """Ask the reverse question for a random sample of symbols and compare."""
        everything = [(rel, s) for rel in sorted(self.files) for s in self.files[rel]["symbols"]]
        sample = random.Random(seed).sample(everything, round(len(everything) * fraction))
        only_in, only_out = [], []
        for rel, symbol in sample:
            incoming = self.incoming(rel, symbol)
            outgoing = {a for a, b in self.edges
                        if b == symbol["id"] and not a.endswith("::<module>")}
            only_in += [[a, symbol["id"]] for a in sorted(incoming - outgoing)]
            only_out += [[a, symbol["id"]] for a in sorted(outgoing - incoming)]
        return {"symbols_checked": len(sample), "only_in_incoming": only_in,
                "only_in_outgoing": only_out}

    def server_typescript(self):
        """The server's own message about which TypeScript it loaded."""
        for message in self.server.notifications:
            text = str(message.get("params", {}).get("message", ""))
            if "Typescript version" in text:
                return text
        return None

    def run(self):
        try:
            for rel in sorted(self.files):
                self.server.open(self.root / rel, language_of(rel))
            for rel in sorted(self.files):
                for site in self.files[rel]["sites"]:
                    self.resolve(rel, site)
            check = self.consistency(0.10, seed=1)
            loaded = self.server_typescript()
        finally:
            self.server.close()
        if not loaded or TS_VERSION not in loaded or "user-setting" not in loaded:
            raise SystemExit(f"language server did not load the pinned TypeScript: {loaded}")
        edges = [{"from": a, "to": b, "kinds": sorted(e["kinds"]), "lines": sorted(e["lines"])}
                 for (a, b), e in sorted(self.edges.items())]
        symbols = {}  # one row per id: overloads and getter/setter pairs share a name
        for rel in sorted(self.files):
            for s in self.files[rel]["symbols"]:
                row = symbols.setdefault(s["id"], {"id": s["id"], "kind": s["kind"],
                                                   "line": s["start"], "end": s["end"]})
                row["line"], row["end"] = min(row["line"], s["start"]), max(row["end"], s["end"])
        return [symbols[k] for k in sorted(symbols)], edges, check


def files_hash(root, rels):
    h = hashlib.sha256()
    for rel in sorted(rels):
        h.update(f"{rel}\0{pipeline.sha256_file(Path(root) / rel)}\n".encode())
    return h.hexdigest()


def extract(root, out_dir, repo, work_dir):
    """Write symbols.jsonl, static.jsonl and meta_static.json into out_dir."""
    meter, clock, started = pipeline.MemoryMeter(), time.monotonic(), pipeline.now()
    others = pipeline.busiest_processes()
    listing = list_symbols(root, Path(work_dir) / "listing.json")
    extractor = Extractor(root, listing)
    symbols, edges, check = extractor.run()
    if not edges:
        raise SystemExit("no edges at all: the language server did not answer usefully")
    pipeline.write_jsonl(out_dir / "symbols.jsonl", symbols)
    pipeline.write_jsonl(out_dir / "static.jsonl", edges)
    by_kind = {}
    for edge in edges:
        for kind in edge["kinds"]:
            by_kind[kind] = by_kind.get(kind, 0) + 1
    meta = {
        "repo_url": repo.get("url"),
        "commit": repo.get("commit"),
        "files_sha256": files_hash(root, listing["files"]),
        "lockfiles_sha256": {n: pipeline.sha256_file(Path(root) / n)
                             for n in LOCKFILES if (Path(root) / n).exists()},
        "node_version": subprocess.run(["node", "--version"], capture_output=True, text=True,
                                       check=True).stdout.strip(),
        "typescript_version": listing["typescript"],
        "typescript_language_server_version":
            json.loads((SERVER / "package.json").read_text(encoding="utf-8"))["version"],
        "tsconfigs": listing["tsconfigs"],
        "dependencies_installed": (Path(root) / "node_modules").is_dir(),
        "scripts_sha256": {p.name: pipeline.sha256_file(p) for p in SCRIPTS},
        "command": [sys.executable, *sys.argv],
        "started": started,
        "other_processes": others,
        "consistency": check,
        "counts": {
            "symbols": len(symbols), "edges": len(edges), "edges_by_kind": by_kind,
            "call_sites": len(extractor.sites),
            "call_sites_without_definition": extractor.no_answer,
            "targets_outside_repo": len(extractor.outside),
            "targets_not_a_symbol": len(extractor.unmapped),
            "unparsable_files": sorted(r for r, i in listing["files"].items() if i["error"]),
        },
        "finished": pipeline.now(),
        "wall_seconds": round(time.monotonic() - clock, 1),
        "peak_memory_mb": meter.peak_mb(),
    }
    pipeline.write_json(out_dir / "meta_static.json", meta)
    print(f"{meta['counts']['symbols']} symbols, {meta['counts']['edges']} edges, "
          f"{meta['wall_seconds']}s, peak {meta['peak_memory_mb']} MB")
    print(f"incoming check on {check['symbols_checked']} symbols: "
          f"{len(check['only_in_incoming'])} only incoming, {len(check['only_in_outgoing'])} only outgoing")


def run_one(repo, force):
    out = TRUTH_DIR / repo["name"]
    files = [out / n for n in ("symbols.jsonl", "static.jsonl", "meta_static.json")]
    if not force and all(f.exists() for f in files):
        if json.loads(files[2].read_text(encoding="utf-8"))["commit"] == repo["commit"]:
            print("already done (use -Force to redo)")
            return
    root = pipeline.clone_dir("typescript", repo)
    if not (root / ".git").exists():
        raise SystemExit(f"not cloned yet: {root}")
    if not (root / "node_modules").is_dir():
        print("WARNING: no node_modules; types from dependencies will not resolve")
    extract(root, out, repo, pipeline.DATA / "work" / "truth-static" / pipeline.repo_key(repo))
    pipeline.publish("typescript", repo["name"], files)


if __name__ == "__main__":
    pipeline.drive(Path(__file__).resolve(), "static-typescript", run_one,
                   pipeline.load_corpus("typescript"))
