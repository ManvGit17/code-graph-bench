"""How each tool is started as an MCP server for Track B, and where its index lives.

One shared copy of each repository (D:\\cgb-data\\track_b\\repos\\<repo>, without node_modules) is
indexed once by every tool, with the same index commands as Track A (the adapters). A tool's
server then runs against that copy, with its own home folder and only the settings below:
  - the home folders are throwaway ones under D:\\cgb-data\\track_b\\home, as in Track A;
  - codegraph: CODEGRAPH_MCP_TOOLS lists the per-question tools, which are off by default
    (the documented variable, the same as Track A);
  - codebase-memory-mcp: its two documented folders, the ones Track A used.
Nothing else is changed from each tool's defaults. prism has no server here: see the plan.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path[:0] = [str(PROJECT / "adapters")]

import base  # noqa: E402
import code_review_graph, codebase_memory, codegraph, gitnexus, graphify, repowise, serena  # noqa: E402,E401

CGB = base.CGB
BASE = CGB / "track_b"
REPOS_DIR = BASE / "repos"
HOME_DIR = BASE / "home"
SERVERS = ("graphify", "codegraph", "codebase-memory-mcp", "gitnexus", "code-review-graph", "serena", "repowise")
LANGUAGE_OF = {"requests": "python", "click": "python", "attrs": "python", "httpx": "python",
               "zustand": "typescript", "h3": "typescript", "hono": "typescript"}


def copy_of(repo):
    return REPOS_DIR / repo


def extra_env(tool):
    """The settings a tool needs besides its home folder (see the header)."""
    if tool == "codegraph":
        return {"CODEGRAPH_MCP_TOOLS": "callers,callees,impact"}
    if tool == "codebase-memory-mcp":
        return {"CBM_CACHE_DIR": str(CGB / "cbm-private/cache"), "CBM_RUNTIME_DIR": str(CGB / "cbm-private/runtime")}
    return {}


def env_for(tool):
    """The environment a server runs in: Track A's clean one, so its index is found."""
    home = HOME_DIR / tool
    env = base.environment(tool, home)
    env.update(extra_env(tool))
    return env


def command(tool, repo):
    """[program, args...] that starts the tool's MCP server on the shared copy."""
    root = copy_of(repo)
    if tool == "graphify":
        return [graphify.BIN / "graphify-mcp.exe", root / "graphify-out/graph.json"]
    if tool == "codegraph":
        return [codegraph.EXE, "serve", "--mcp", "--no-telemetry"]
    if tool == "codebase-memory-mcp":
        return [codebase_memory.EXE]
    if tool == "gitnexus":
        return [gitnexus.EXE, "mcp"]
    if tool == "code-review-graph":
        return [code_review_graph.EXE, "serve"]
    if tool == "serena":
        return [serena.EXE, "start-mcp-server", "--project", root, "--enable-web-dashboard", "false",
                "--enable-gui-log-window", "false"]
    if tool == "repowise":
        return [repowise.EXE, "mcp", root]
    raise KeyError(tool)
