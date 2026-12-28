"""Java static truth: call edges Eclipse JDT LS can prove. Rules in docs/truth-java.md.

The list of symbols and call sites comes from the JDK's own parser (ListSymbols.java). Each call
site is then resolved with "go to definition" on JDT LS, after it has imported the Maven project
with every dependency already in D:\\cgb-data\\m2 (java_envs.py), offline.
The same session also asks which methods implement or override each method (overrides.jsonl,
used by scoring only) and runs the reverse check (incomingCalls on a random 10%).
"""
import collections
import hashlib
import json
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "shared"))

import pipeline  # noqa: E402
from lsp import LanguageServer, LspError  # noqa: E402

JDTLS_VERSION = "1.64.0"
JDTLS = pipeline.DATA / "tools" / "jdtls" / JDTLS_VERSION
M2 = pipeline.DATA / "m2"
MAVEN_SETTINGS = M2 / "settings.xml"
TRUTH_DIR = pipeline.DATA / "truth" / "java"
SCRIPTS = [Path(__file__), HERE / "ListSymbols.java",
           HERE.parent / "shared" / "lsp.py", HERE.parent / "shared" / "pipeline.py"]
INITIALISERS = (".<clinit>", ".<initializer>")

# vscode-java's setting names. Maven import on, offline (dependencies are fetched beforehand by
# java_envs.py), Gradle off, no background build: navigation needs none of it.
SETTINGS = {"java": {
    "import": {"maven": {"enabled": True, "offline": {"enabled": True}},
               "gradle": {"enabled": False}},
    "configuration": {"maven": {"userSettings": str(MAVEN_SETTINGS)},
                      "updateBuildConfiguration": "automatic"},
    "autobuild": {"enabled": False},
    "maven": {"downloadSources": False},
}}


def maven_settings(repo, work_dir):
    """The Maven settings file JDT LS imports with.

    JDT LS's Maven import gives a project one Java level, its main code's. A repo whose tests
    need a newer one (gson: main code 8, tests 11 and 17) sets `jdt_java_release` in
    corpus/java.toml, and gets a copy of the shared settings with that level as an active
    profile's `maven.compiler.release`. Without it the tests' `var`, `<>` on anonymous classes
    and records do not compile in JDT LS, and calls inside them get no target.
    """
    release = repo.get("jdt_java_release")
    if not release:
        return MAVEN_SETTINGS
    profile = (f"  <profiles><profile><id>cgb-java-level</id>\n"
               f"    <properties><maven.compiler.release>{release}</maven.compiler.release></properties>\n"
               f"  </profile></profiles>\n"
               f"  <activeProfiles><activeProfile>cgb-java-level</activeProfile></activeProfiles>\n")
    text = MAVEN_SETTINGS.read_text(encoding="utf-8").replace("</settings>", profile + "</settings>")
    path = Path(work_dir) / "settings.xml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def jdt_settings(maven_settings_file):
    settings = json.loads(json.dumps(SETTINGS))
    settings["java"]["configuration"]["maven"]["userSettings"] = str(maven_settings_file)
    return settings


def list_symbols(root, out_file):
    out_file.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["java", str(HERE / "ListSymbols.java"), str(root), str(out_file)], check=True)
    return json.loads(out_file.read_text(encoding="utf-8"))


def uri_path(uri):
    return Path(url2pathname(unquote(urlparse(uri).path))).resolve()


def server_command(workspace):
    launcher = sorted((JDTLS / "plugins").glob("org.eclipse.equinox.launcher_*.jar"))[-1]
    return ["java", "-Declipse.application=org.eclipse.jdt.ls.core.id1",
            "-Dosgi.bundles.defaultStartLevel=4", "-Declipse.product=org.eclipse.jdt.ls.core.product",
            "-Dosgi.checkConfiguration=true",
            f"-Dosgi.sharedConfiguration.area={JDTLS / 'config_win'}",
            "-Dosgi.sharedConfiguration.area.readOnly=true", "-Dosgi.configuration.cascaded=true",
            "-Xms100m", "-Xmx2G", "--add-modules=ALL-SYSTEM",
            "--add-opens", "java.base/java.util=ALL-UNNAMED",
            "--add-opens", "java.base/java.lang=ALL-UNNAMED",
            "-jar", str(launcher),
            "-configuration", str(workspace / "config"), "-data", str(workspace / "data")]


class Extractor:
    def __init__(self, root, listing, workspace, settings=SETTINGS):
        self.root = Path(root).resolve()
        self.files = listing["files"]
        self.by_position, self.symbols = {}, {}
        self.sites = {}
        for rel, info in self.files.items():
            for s in info["symbols"]:
                self.by_position[rel, s["line"], s["col"]] = s
                self.symbols[s["id"]] = s
            for site in info["sites"]:
                self.sites[rel, site["line"], site["col"]] = site
        self.edges = {}
        self.outside = set()   # targets outside the repo (the JDK, Maven dependencies)
        self.unmapped = set()  # in the repo, but not a listed symbol (a field, a record component)
        self.no_answer = 0     # call sites the server could not resolve at all
        self.no_answer_sites = []  # [file, line, col, name] of each, for the meta file
        # A fresh workspace each time: JDT LS keeps an index there, and an old one could leak in.
        self.workspace = workspace
        shutil.rmtree(workspace, ignore_errors=True)
        workspace.mkdir(parents=True)
        # classFileContentsSupport: a target in a jar comes back as a jdt:// location, so it is
        # counted as outside the repo instead of looking like a call the server could not resolve.
        options = {"settings": settings,
                   "extendedClientCapabilities": {"classFileContentsSupport": True}}
        self.server = LanguageServer(server_command(workspace), self.root, settings,
                                     options=options, configuration=settings)
        self.server.wait_for(lambda m: m.get("method") == "language/status"
                             and m["params"].get("type") == "ServiceReady", 1800)

    def project_status(self):
        """What JDT LS said about the Maven import: its last ProjectStatus, and its errors."""
        status = [m["params"]["message"] for m in self.server.notifications
                  if m.get("method") == "language/status" and m["params"].get("type") == "ProjectStatus"]
        errors = [m["params"]["message"].splitlines()[0][:300] for m in self.server.notifications
                  if m.get("method") == "window/logMessage" and m["params"].get("type") == 1]
        return {"last": status[-1] if status else None, "errors": errors[:10],
                "error_count": len(errors)}

    def compile_errors(self, timeout=300):
        """Files JDT LS cannot compile: inside broken code, calls can lose their target.

        JDT LS reports a file's errors some time after it is opened, and clears them when it is
        closed, so this runs at the end: open every file, read diagnostics until every file has
        been reported on (or the timeout), then close them all.
        """
        # Matched by decoded path, not by URI text: Python writes "@" as "%40", JDT LS as "@",
        # and every corpus clone's folder name has one (gson@e44a74aa3147).
        uris = [(self.root / rel).as_uri() for rel in self.files]
        start = len(self.server.notifications)
        for rel in sorted(self.files):
            self.server.open(self.root / rel, "java")
        reported, deadline = {}, time.monotonic() + timeout
        while True:
            self.server.request("workspace/symbol", {"query": "cgb-drain"})  # reads pending notices
            for m in self.server.notifications[start:]:
                rel = (self.relative(m["params"]["uri"])
                       if m.get("method") == "textDocument/publishDiagnostics" else None)
                if rel:
                    reported[rel] = [d for d in m["params"]["diagnostics"] if d.get("severity") == 1]
            start = len(self.server.notifications)
            if len(reported) == len(uris) or time.monotonic() > deadline:
                break
            time.sleep(5)
        for uri in uris:
            self.server.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
        files = {rel: e for rel, e in reported.items() if e}
        return {"files_reported_on": len(reported), "files_listed": len(uris),
                "files": len(files), "errors": sum(len(e) for e in files.values()),
                "by_file": {f: [len(e), f"line {e[0]['range']['start']['line'] + 1}: "
                                + e[0]["message"][:150]]
                            for f, e in sorted(files.items())[:40]}}

    def locations(self, method, rel, line, col):
        found = self.server.request(method, {
            "textDocument": {"uri": (self.root / rel).as_uri()},
            "position": {"line": line - 1, "character": col}}) or []
        for loc in found if isinstance(found, list) else [found]:
            rng = loc.get("targetSelectionRange") or loc.get("range")
            yield (loc.get("uri") or loc.get("targetUri"),
                   rng["start"]["line"] + 1, rng["start"]["character"])

    def relative(self, uri):
        """The repo file a location is in, or None if it is outside the repo."""
        if not uri.startswith("file:"):
            return None  # jdt://contents/... : a class in a jar
        path = uri_path(uri)
        if not path.is_relative_to(self.root):
            return None
        rel = path.relative_to(self.root).as_posix()
        return rel if rel in self.files else None

    def target(self, uri, line, col):
        """A definition location -> the symbol it is, or None."""
        rel = self.relative(uri)
        if rel is None:
            self.outside.add((uri, line))
            return None
        # Exact position only: a record component or field on a method's line is not that method.
        symbol = self.by_position.get((rel, line, col))
        if symbol is None:
            self.unmapped.add((uri, line))
        return symbol

    def owner_class(self, symbol):
        """Class.<init>(...) -> Class."""
        return self.symbols.get(symbol["id"].rsplit(".<init>(", 1)[0])

    def resolve(self, rel, site):
        # At the first character of a method reference's name (`Lib::|over`) JDT LS answers with
        # the functional interface's method (Consumer.accept); one character in, with the target.
        col = site["col"] + (1 if site["kind"] == "reference" else 0)
        found = list(self.locations("textDocument/definition", rel, site["line"], col))
        if not found:
            self.no_answer += 1
            self.no_answer_sites.append([rel, site["line"], site["col"], site.get("name")])
        for where in found:
            symbol = self.target(*where)
            if symbol:
                self.add(site, symbol)

    def add(self, site, symbol):
        kind = site["kind"]
        if kind in ("super", "this"):
            if not symbol.get("constructs"):
                return  # the class has no constructor written in the source
            kinds = {"call"}
        elif kind == "ctor" or (kind == "reference" and site["name"] == "new"):
            if symbol.get("constructs"):  # `new C()` points at the class, not its constructor
                symbol = self.owner_class(symbol) or symbol
            if symbol["kind"] not in ("class", "interface"):
                return
            kinds = {"reference"} if kind == "reference" else {"ctor"}
        else:
            if symbol["kind"] != "method":
                return  # a name that is not a method, e.g. a class named like the call
            kinds = {"reference"} if kind == "reference" else {"call"}
        caller = site["caller"]
        if caller.endswith(INITIALISERS):
            kinds.add("module")
        edge = self.edges.setdefault((caller, symbol["id"]), {"kinds": set(), "lines": set()})
        edge["kinds"] |= kinds
        edge["lines"].add(site["line"])

    def implementations(self):
        """{declared, implementation} pairs: methods that implement or override another."""
        pairs, from_parent = set(), set()
        for rel in sorted(self.files):
            for s in self.files[rel]["symbols"]:
                if s["kind"] != "method" or s.get("static") or s.get("constructs"):
                    continue
                for where in self.locations("textDocument/implementation", rel, s["line"], s["col"]):
                    other = self.target(*where)
                    if other and other["kind"] == "method" and other["id"] != s["id"]:
                        pairs.add((s["id"], other["id"]))
                # The other direction: the method this one overrides. "implementation" misses
                # overrides whose parameter is a type variable in the parent, such as gson's
                # TypeAdapter<T>.write(JsonWriter, T) overridden by write(JsonWriter, User).
                for found in self.server.request("java/findLinks", {
                        "type": "superImplementation",
                        "position": {"textDocument": {"uri": (self.root / rel).as_uri()},
                                     "position": {"line": s["line"] - 1, "character": s["col"]}}}) or []:
                    where = self.relative(found["uri"])
                    start = found["range"]["start"]
                    parent = self.by_position.get((where, start["line"] + 1, start["character"]))
                    if parent and parent["kind"] == "method" and parent["id"] != s["id"]:
                        from_parent.add((parent["id"], s["id"]))
        self.pairs_only_from_parent = len(from_parent - pairs)
        pairs |= from_parent
        return [{"declared": d, "implementation": i} for d, i in sorted(pairs)]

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
                    if site and site["kind"] != "reference" and not site["caller"].endswith(INITIALISERS):
                        callers.add(site["caller"])
        return callers

    def consistency(self, fraction, seed):
        """Ask the reverse question for a random sample of methods and compare."""
        methods = [(rel, s) for rel in sorted(self.files) for s in self.files[rel]["symbols"]
                   if s["kind"] == "method"]
        sample = random.Random(seed).sample(methods, round(len(methods) * fraction))
        only_in, only_out, failed = [], [], []
        for rel, symbol in sample:
            try:
                incoming = self.incoming(rel, symbol)
            except LspError as error:
                # A bug inside JDT LS on one query (seen on gson: a NullPointerException in its
                # compiler) is listed, not fatal: the check is a sample. A server that died is.
                if self.server.process.poll() is not None:
                    raise
                failed.append({"symbol": symbol["id"], "error": str(error).splitlines()[0][:300]})
                continue
            outgoing = {a for (a, b), e in self.edges.items()
                        if b == symbol["id"] and "call" in e["kinds"] and not a.endswith(INITIALISERS)}
            only_in += [[a, symbol["id"]] for a in sorted(incoming - outgoing)]
            only_out += [[a, symbol["id"]] for a in sorted(outgoing - incoming)]
        return {"symbols_checked": len(sample) - len(failed), "only_in_incoming": only_in,
                "only_in_outgoing": only_out, "server_failed_on": failed}

    def run(self):
        clock, done, total = time.monotonic(), 0, len(self.sites)
        try:
            for rel in sorted(self.files):
                self.server.open(self.root / rel, "java")
                for site in self.files[rel]["sites"]:
                    self.resolve(rel, site)
                    done += 1
                    if done % 2000 == 0:
                        progress(f"{done}/{total} call sites, {time.monotonic() - clock:.0f}s")
                self.server.notify("textDocument/didClose",
                                   {"textDocument": {"uri": (self.root / rel).as_uri()}})
            progress(f"all {total} call sites, {time.monotonic() - clock:.0f}s; implementations next")
            overrides = self.implementations()
            progress(f"{len(overrides)} implementation pairs, {time.monotonic() - clock:.0f}s; reverse check next")
            check = self.consistency(0.10, seed=1)
            status = self.project_status()  # after everything: errors can be logged at any time
            progress("checking which files compile")
            status["compile_errors"] = self.compile_errors()
        finally:
            self.server.close()
        status["workspace_log"] = workspace_errors(self.workspace)
        edges = [{"from": a, "to": b, "kinds": sorted(e["kinds"]), "lines": sorted(e["lines"])}
                 for (a, b), e in sorted(self.edges.items())]
        symbols = []
        for rel in sorted(self.files):
            for s in self.files[rel]["symbols"]:
                row = {"id": s["id"], "kind": s["kind"], "line": s["line"], "start": s["start"],
                       "end": s["end"]}
                row.update({k: True for k in ("constructs", "static", "abstract", "test") if s.get(k)})
                symbols.append(row)
        return sorted(symbols, key=lambda r: r["id"]), edges, overrides, check, status


def progress(text):
    """The log is read while the step runs: say how far it is."""
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def workspace_errors(workspace):
    """Errors in JDT LS's own log (.metadata/.log), which it does not always send to the client:
    an incomplete Maven import shows up here, e.g. a folder that is not on the build path."""
    log = workspace / "data" / ".metadata" / ".log"
    if not log.exists():
        return {"errors": 0, "messages": []}
    entries = log.read_text(encoding="utf-8", errors="replace").split("!ENTRY ")[1:]
    errors = [e for e in entries if e.split(" ", 2)[1:2] == ["4"]]  # severity 4 is ERROR
    messages = sorted({line.removeprefix("!MESSAGE ").strip()[:200] for e in errors
                       for line in e.splitlines() if line.startswith("!MESSAGE")})
    return {"errors": len(errors), "messages": messages[:20]}


def files_hash(root, rels):
    h = hashlib.sha256()
    for rel in sorted(rels):
        h.update(f"{rel}\0{pipeline.sha256_file(Path(root) / rel)}\n".encode())
    return h.hexdigest()


def tool_versions():
    java = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines()
    plugin = sorted((JDTLS / "plugins").glob("org.eclipse.jdt.ls.core_*.jar"))
    return {"java_version": java[0] if java else None,
            "jdtls_version": JDTLS_VERSION,
            "jdtls_core_plugin": plugin[-1].name if plugin else None}


def extract(root, out_dir, repo, work_dir):
    """Write symbols.jsonl, static.jsonl, overrides.jsonl and meta_static.json into out_dir."""
    meter, clock, started = pipeline.MemoryMeter(), time.monotonic(), pipeline.now()
    others = pipeline.busiest_processes()
    work_dir = Path(work_dir)
    progress("listing symbols")
    listing = list_symbols(root, work_dir / "listing.json")
    progress("starting JDT LS and importing the Maven project")
    settings_file = maven_settings(repo, work_dir)
    extractor = Extractor(root, listing, work_dir / "jdtls", jdt_settings(settings_file))
    symbols, edges, overrides, check, status = extractor.run()
    if not edges:
        raise SystemExit(f"no edges at all: JDT LS did not answer usefully ({status})")
    pipeline.write_jsonl(out_dir / "symbols.jsonl", symbols)
    pipeline.write_jsonl(out_dir / "static.jsonl", edges)
    pipeline.write_jsonl(out_dir / "overrides.jsonl", overrides)
    by_kind = {}
    for edge in edges:
        for kind in edge["kinds"]:
            by_kind[kind] = by_kind.get(kind, 0) + 1
    poms = sorted(p.relative_to(root).as_posix() for p in Path(root).rglob("pom.xml")
                  if not set(p.relative_to(root).parts) & {"target", ".git"})
    meta = {
        "repo_url": repo.get("url"),
        "commit": repo.get("commit"),
        "scope": repo.get("root", ""),
        "files_sha256": files_hash(root, listing["files"]),
        "poms_sha256": {p: pipeline.sha256_file(Path(root) / p) for p in poms},
        "parser_java_version": listing["java"],
        **tool_versions(),
        "maven_settings": str(settings_file),
        "jdt_java_release": repo.get("jdt_java_release"),
        "maven_import": status,
        "scripts_sha256": {p.name: pipeline.sha256_file(p) for p in SCRIPTS},
        "command": [sys.executable, *sys.argv],
        "started": started,
        "other_processes": others,
        "consistency": check,
        "counts": {
            "symbols": len(symbols), "edges": len(edges), "edges_by_kind": by_kind,
            "implementation_pairs": len(overrides),
            "implementation_pairs_only_from_parent_query": extractor.pairs_only_from_parent,
            "call_sites": len(extractor.sites),
            "call_sites_without_definition": extractor.no_answer,
            "call_sites_without_definition_by_folder": dict(collections.Counter(
                f.rsplit("/", 1)[0] for f, *_ in extractor.no_answer_sites).most_common()),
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
          f"{len(overrides)} implementation pairs, {meta['wall_seconds']}s, peak {meta['peak_memory_mb']} MB")
    print(f"Maven import: {status['last']}, {status['error_count']} errors logged, "
          f"{status['workspace_log']['errors']} errors in JDT LS's own log")
    errors = status["compile_errors"]
    print(f"compile errors: {errors['errors']} in {errors['files']} files "
          f"({errors['files_reported_on']} of {errors['files_listed']} files reported on)")
    for message in status["workspace_log"]["messages"]:
        print(f"    JDT LS error: {message}")
    if check["server_failed_on"]:
        print(f"JDT LS failed on {len(check['server_failed_on'])} reverse-check queries (listed in meta)")
    print(f"incoming check on {check['symbols_checked']} methods: "
          f"{len(check['only_in_incoming'])} only incoming, {len(check['only_in_outgoing'])} only outgoing")


def source_root(repo):
    """The folder the key covers: the clone, or one module of it (corpus/java.toml `root`)."""
    return pipeline.clone_dir("java", repo) / repo.get("root", "")


def run_one(repo, force):
    out = TRUTH_DIR / repo["name"]
    names = ("symbols.jsonl", "static.jsonl", "overrides.jsonl", "meta_static.json")
    files = [out / n for n in names]
    if not force and all(f.exists() for f in files):
        if json.loads(files[3].read_text(encoding="utf-8"))["commit"] == repo["commit"]:
            print("already done (use -Force to redo)")
            return
    if not (pipeline.clone_dir("java", repo) / ".git").exists():
        raise SystemExit(f"not cloned yet: {pipeline.clone_dir('java', repo)}")
    extract(source_root(repo), out, repo,
            pipeline.DATA / "work" / "truth-static" / pipeline.repo_key(repo))
    pipeline.publish("java", repo["name"], files)


if __name__ == "__main__":
    pipeline.drive(Path(__file__).resolve(), "static-java", run_one, pipeline.load_corpus("java"))
