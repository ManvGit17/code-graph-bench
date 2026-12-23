"""Phase 0 smoke test: each tool indexes the fixture and is asked who calls three functions.

    python scripts/smoke.py <tool> [<tool> ...]

Each language folder of fixture/ is copied to D:\\cgb-data\\work\\<tool>\\<language> (tools
write index folders into the repo they index) and indexed on its own. Everything a
tool prints is stored unparsed under results/phase0/<tool>/<language>/.

This is a smoke test ("does it run and answer"), not a score. Adapters come in Phase 2.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CGB = Path("D:/cgb-data")
TOOLS = CGB / "tools"
LANGS = ("python", "typescript", "java")

# The three questions per language: (function id as in expected.json, its short name).
# Expected callers: line total <- subtotal (direct); subtotal <- checkout + a test (through a
# re-export alias); clamp <- HalfOff.apply + checkout (through an import alias / static import).
QUERIES = {
    "python": ["shop/pricing.py::line_total", "shop/pricing.py::subtotal", "shop/util.py::clamp"],
    "typescript": ["src/pricing.ts::lineTotal", "src/pricing.ts::subtotal", "src/util.ts::clamp"],
    "java": ["src/main/java/shop/Pricing.java::Pricing.lineTotal",
             "src/main/java/shop/Pricing.java::Pricing.subtotal",
             "src/main/java/shop/Util.java::Util.clamp"],
}


def split(ident):
    path, qualified = ident.split("::")
    return path, qualified, qualified.split(".")[-1]


def environment(tool):
    home = CGB / "home" / tool
    for sub in ("AppData/Roaming", "AppData/Local"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update({
        "HOME": str(home), "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData/Roaming"), "LOCALAPPDATA": str(home / "AppData/Local"),
        "UV_CACHE_DIR": str(CGB / "cache/uv"), "npm_config_cache": str(CGB / "cache/npm"),
        "HF_HOME": str(CGB / "cache/huggingface"),
        "DO_NOT_TRACK": "1", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1",
    })
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        env.pop(key, None)  # no tool may reach a paid model
    if tool == "codebase-memory-mcp":
        # Its documented settings; the folders must be owner-only or it refuses to start (docs/tools.md).
        env["CBM_CACHE_DIR"] = str(CGB / "cbm-private/cache")
        env["CBM_RUNTIME_DIR"] = str(CGB / "cbm-private/runtime")
    return env


def run(log, command, env, cwd, timeout=900, check=True):
    command = [str(c) for c in command]
    started = time.time()
    done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    with open(log, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"$ {subprocess.list2cmdline(command)}\n{done.stdout}{done.stderr}"
                f"[exit {done.returncode}, {time.time() - started:.1f}s]\n\n")
    if check and done.returncode:
        raise RuntimeError(f"exit {done.returncode}: {command[0]} (see {log})")
    return done.stdout


def mcp(out, calls, server, env, cwd):
    (out / "calls.json").write_text(json.dumps(calls, indent=2) + "\n", encoding="utf-8")
    env = dict(env, CGB_FIXTURE=str(cwd))
    command = [sys.executable, str(REPO / "scripts/mcp_call.py"), str(out / "calls.json"), "--", *map(str, server)]
    done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=900)
    (out / "raw.jsonl").write_text(done.stdout, encoding="utf-8", newline="\n")
    (out / "server-stderr.log").write_text(done.stderr[-20000:], encoding="utf-8", newline="\n")
    if done.returncode:
        print(f"    MCP exit {done.returncode}: see {out}")


def cli_queries(out, commands, env, cwd):
    for command in commands:
        run(out / "raw.txt", command, env, cwd, check=False)


def npm_bin(tool, version, name):
    return TOOLS / tool / version / "node_modules/.bin" / f"{name}.cmd"


def py_bin(tool, version, name):
    return TOOLS / tool / version / "Scripts" / f"{name}.exe"


def codegraph(lang, repo, out, env):
    exe = npm_bin("codegraph", "1.6.7", "codegraph")
    run(out / "index.log", [exe, "init", "-y", repo], env, repo)
    cli_queries(out, [[exe, "callers", split(q)[2], "-p", repo, "--json"] for q in QUERIES[lang]], env, repo)
    # The default MCP surface is the single tool codegraph_explore.
    mcp(out, [{"tool": "codegraph_explore", "arguments": {"query": split(QUERIES[lang][1])[2], "projectPath": "$FIXTURE"}}],
        [exe, "serve", "--mcp", "--no-telemetry"], env, repo)
    run(out / "index.log", [exe, "daemon", "--help"], env, repo, check=False)


def codebase_memory(lang, repo, out, env):
    exe = TOOLS / "codebase-memory-mcp/0.13.0/codebase-memory-mcp.exe"
    run(out / "index.log", [exe, "cli", "index_repository", "--repo-path", repo.as_posix()], env, repo)
    listed = run(out / "index.log", [exe, "cli", "list_projects", "--format", "json"], env, repo)
    projects = json.loads(listed[listed.index("{"):])["projects"]
    name = next(p["name"] for p in projects if p["root_path"].lower().replace("\\", "/") == repo.as_posix().lower())
    mcp(out, [{"tool": "trace_path", "arguments": {"project": name, "function_name": split(q)[2],
                                                    "direction": "inbound", "include_tests": True}}
              for q in QUERIES[lang]], [exe], env, repo)


def gitnexus(lang, repo, out, env):
    exe = npm_bin("gitnexus", "1.6.12", "gitnexus")
    # --skip-git: the fixture copy is not a git repository. --index-only: no AGENTS.md/skill files.
    run(out / "index.log", [exe, "analyze", "--skip-git", "--index-only", repo], env, repo)
    mcp(out, [{"tool": "context", "arguments": {"name": split(q)[2], "repo": lang}} for q in QUERIES[lang]],
        [exe, "mcp"], env, repo)


def code_review_graph(lang, repo, out, env):
    exe = py_bin("code-review-graph", "2.4.0.1", "code-review-graph")
    run(out / "index.log", [exe, "build", "--repo", repo], env, repo)
    mcp(out, [{"tool": "query_graph_tool", "arguments": {"pattern": "callers_of", "target": split(q)[2],
                                                          "repo_root": "$FIXTURE"}} for q in QUERIES[lang]],
        [exe, "serve"], env, repo)


def serena(lang, repo, out, env):
    exe = py_bin("serena", "2.1.0", "serena")
    run(out / "index.log", [exe, "project", "create", repo, "--language", lang, "--index"], env, repo)
    # Default interface is one tool, serena_repl, that runs Python against the language server.
    calls = [{"tool": "initial_instructions"}]
    for q in QUERIES[lang]:
        path, qualified, name = split(q)
        code = f"s.lsp.find_referencing_symbols({qualified.replace('.', '/')!r}, {path!r})"
        calls.append({"tool": "serena_repl", "arguments": {"code": code, "session": "$SESSION"}})
    server = [exe, "start-mcp-server", "--project", repo, "--enable-web-dashboard", "false",
              "--enable-gui-log-window", "false"]
    mcp(out, calls, server, env, repo)


def graphify(lang, repo, out, env):
    exe = py_bin("graphify", "0.9.131", "graphify")
    run(out / "index.log", [exe, "update", repo], env, repo)
    mcp(out, [{"tool": "get_neighbors", "arguments": {"label": split(q)[2]}} for q in QUERIES[lang]],
        [py_bin("graphify", "0.9.131", "graphify-mcp"), repo / "graphify-out/graph.json"], env, repo)


def codegraphcontext(lang, repo, out, env):
    exe = py_bin("codegraphcontext", "0.6.15", "cgc")
    run(out / "index.log", [exe, "index", repo], env, repo)
    mcp(out, [{"tool": "analyze_code_relationships",
               "arguments": {"query_type": "find_callers", "target": split(q)[2], "repo_path": "$FIXTURE"}}
              for q in QUERIES[lang]], [exe, "mcp", "start"], env, repo)


def jcodemunch(lang, repo, out, env):
    exe = py_bin("jcodemunch", "1.108.558", "jcodemunch-mcp")
    run(out / "index.log", [exe, "index", repo], env, repo)
    listed = run(out / "index.log", [exe, "list-repos"], env, repo)
    name = next((w for w in listed.split() if w.startswith(("local/", f"{lang}-"))), lang)
    # A new install lists a six-tool front door; catalogue actions are called through "order".
    mcp(out, [{"tool": "order", "arguments": {"action": "get_call_hierarchy",
                                               "args": {"repo": name, "symbol_id": split(q)[2], "direction": "callers"}}}
              for q in QUERIES[lang]], [exe], env, repo)


def repowise(lang, repo, out, env):
    exe = py_bin("repowise", "0.64.1", "repowise")
    run(out / "index.log", [exe, "init", "--yes", "--no-prose", repo], env, repo)
    mcp(out, [{"tool": "get_context", "arguments": {"targets": [q], "include": ["callers"]}} for q in QUERIES[lang]],
        [exe, "mcp", repo], env, repo)


def prism(lang, repo, out, env):
    exe = py_bin("prism", "1.0.0", "prism")
    if lang == "typescript":
        run(out / "index.log", [exe, "index", repo, "--no-embed", "--store", "memory"], env, repo, check=False)
    # prism's MCP tools are review tools with no caller query, so this uses its CLI (in-memory graph).
    cli_queries(out, [[exe, "graph", "callers", split(q)[1], "--path", repo] for q in QUERIES[lang]], env, repo)


def optave_codegraph(lang, repo, out, env):
    exe = npm_bin("optave-codegraph", "3.17.0", "codegraph")
    run(out / "index.log", [exe, "build", repo], env, repo)
    mcp(out, [{"tool": "query", "arguments": {"name": split(q)[2], "depth": 1}} for q in QUERIES[lang]],
        [exe, "mcp"], env, repo)


RUNNERS = {
    "codegraph": codegraph, "codebase-memory-mcp": codebase_memory, "gitnexus": gitnexus,
    "code-review-graph": code_review_graph, "serena": serena, "graphify": graphify,
    "codegraphcontext": codegraphcontext, "jcodemunch": jcodemunch, "repowise": repowise,
    "prism": prism, "optave-codegraph": optave_codegraph,
}


def fixture_hash():
    digest = hashlib.sha256()
    for path in sorted((REPO / "fixture").rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(REPO).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def remove(path):
    def writable(func, name, _):
        os.chmod(name, stat.S_IWRITE)
        func(name)
    if path.exists():
        shutil.rmtree(path, onerror=writable)


def main():
    for tool in sys.argv[1:]:
        env = environment(tool)
        # Start each run from an empty tool home, so no old index can answer.
        remove(CGB / "home" / tool)
        env = environment(tool)
        results = REPO / "results/phase0" / tool
        remove(results)
        lock = tomllib.loads((REPO / "tools.lock.toml").read_text(encoding="utf-8"))["tools"]
        status = {"tool": tool, "version": lock[tool]["version"], "fixture_sha256": fixture_hash(), "languages": {}}
        for lang in LANGS:
            repo = CGB / "work" / tool / lang
            remove(repo)
            shutil.copytree(REPO / "fixture" / lang, repo)
            out = results / lang
            out.mkdir(parents=True)
            print(f"{tool} {lang}", flush=True)
            try:
                RUNNERS[tool](lang, repo, out, env)
                status["languages"][lang] = "ran"
            except Exception as exc:  # record the failure and go on to the next language
                status["languages"][lang] = f"failed: {type(exc).__name__}: {exc}"
                print("   ", status["languages"][lang])
        (results / "meta.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
