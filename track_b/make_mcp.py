"""Write the project's .mcp.json for one repository: the seven tool servers, each on its index.

    python track_b/make_mcp.py <repo>          write D:\\gh-code-graph-bench\\.mcp.json
    python track_b/make_mcp.py <repo> --check  only check that every program and index exists

A session loads .mcp.json when it starts, so a new repository means a new .mcp.json and a
restart. Servers that read their repository from the working directory start through `cmd /c
cd /d <repo> && ...`; .cmd programs need cmd as well.
"""
import json
import subprocess
import sys

import servers

TARGET = servers.PROJECT / ".mcp.json"
NEEDS_CD = {"codegraph", "codebase-memory-mcp", "gitnexus", "code-review-graph"}
ENV_KEYS = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "UV_CACHE_DIR", "npm_config_cache", "HF_HOME",
            "DO_NOT_TRACK", "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE", "NO_COLOR", *("CODEGRAPH_MCP_TOOLS",
            "CBM_CACHE_DIR", "CBM_RUNTIME_DIR"))


def entry(tool, repo):
    parts = [str(p) for p in servers.command(tool, repo)]
    env = {k: v for k, v in servers.env_for(tool).items() if k in ENV_KEYS}
    program = parts[0]
    if tool in NEEDS_CD or program.endswith(".cmd"):
        line = subprocess.list2cmdline(parts)
        if tool in NEEDS_CD:
            line = f'cd /d {servers.copy_of(repo)} && {line}'
        return {"command": "cmd", "args": ["/c", line], "env": env}
    return {"command": program, "args": parts[1:], "env": env}


def problems(repo):
    """What is missing: a program, the shared copy, or a tool's index."""
    found = []
    if not servers.copy_of(repo).is_dir():
        found.append(f"no shared copy: {servers.copy_of(repo)}")
    for tool in servers.SERVERS:
        if not servers.command(tool, repo)[0].exists():
            found.append(f"{tool}: program missing: {servers.command(tool, repo)[0]}")
    if not (servers.copy_of(repo) / "graphify-out/graph.json").exists():
        found.append("graphify: no graph.json (run index_repo.py)")
    for tool in servers.SERVERS:
        if not (servers.HOME_DIR / tool).is_dir():
            found.append(f"{tool}: no home folder (run index_repo.py)")
    return found


def main():
    repo = sys.argv[1]
    if repo not in servers.LANGUAGE_OF:
        sys.exit(f"unknown repo {repo}; one of {', '.join(servers.LANGUAGE_OF)}")
    missing = problems(repo)
    if "--check" in sys.argv:
        for line in missing or ["everything is in place"]:
            print(line)
        return
    config = {"mcpServers": {tool: entry(tool, repo) for tool in servers.SERVERS}}
    TARGET.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {TARGET} for {repo} with {len(config['mcpServers'])} servers")
    for line in missing:
        print("not ready:", line)


if __name__ == "__main__":
    main()
