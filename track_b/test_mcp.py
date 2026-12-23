"""The generated .mcp.json is well formed and points where the indexer puts things."""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent)]

import make_mcp  # noqa: E402
import make_tasks  # noqa: E402
import render  # noqa: E402
import servers  # noqa: E402


def test_every_server_has_a_program_environment_and_its_own_home():
    for repo in servers.LANGUAGE_OF:
        for tool in servers.SERVERS:
            e = make_mcp.entry(tool, repo)
            assert e["command"] and e["args"] is not None
            assert e["env"]["HOME"].startswith(str(servers.HOME_DIR / tool))
            joined = " ".join(e["args"])
            if tool in make_mcp.NEEDS_CD:
                assert str(servers.copy_of(repo)) in joined and joined.startswith("/c cd /d") is False or "cd /d" in joined


def test_tool_specific_settings_are_only_the_two_written_down():
    assert make_mcp.entry("codegraph", "h3")["env"]["CODEGRAPH_MCP_TOOLS"] == "callers,callees,impact"
    assert "CBM_CACHE_DIR" in make_mcp.entry("codebase-memory-mcp", "h3")["env"]
    for tool in ("graphify", "gitnexus", "serena", "repowise", "code-review-graph"):
        assert not {"CODEGRAPH_MCP_TOOLS", "CBM_CACHE_DIR"} & set(make_mcp.entry(tool, "h3")["env"])


def test_the_prompt_points_at_the_shared_copy_and_every_arm_has_a_server():
    task = json.loads((Path(__file__).resolve().parent / "tasks.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert str(servers.copy_of(task["repo"])) in render.render(task, "baseline")
    assert set(make_tasks.ARMS) - {"baseline"} == set(servers.SERVERS)
