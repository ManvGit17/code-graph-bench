"""code-review-graph: query_graph_tool with callers_of, callees_of and tests_for."""
import json
import re

from base import Adapter, McpServer, Parsed, Ref, TOOLS, run

EXE = TOOLS / "code-review-graph/2.4.0.1/Scripts/code-review-graph.exe"
PATTERNS = {"callers": "callers_of", "callees": "callees_of", "tests": "tests_for"}


class CodeReviewGraph(Adapter):
    name = "code-review-graph"
    supports = tuple(PATTERNS)  # its impact query starts from changed files, not from a symbol

    def index(self):
        done = run([EXE, "build", "--repo", self.repo], self.env, self.repo, self.log)
        self.server = McpServer([EXE, "serve"], self.env, self.repo, self.work / "server.log")
        return {"output": (done["stdout"] + done["stderr"])[-2000:]}

    def ask(self, question, symbol):
        root = self.repo.as_posix()
        raw = {"calls": [], "root": root}
        self.mcp(raw, "query_graph_tool", {
            "pattern": PATTERNS[question], "repo_root": root, "max_results": 100000,
            "target": f"{root}/{symbol['path']}::{symbol['qualname']}"})
        return raw

    def parse(self, question, symbol, raw):
        call = raw["calls"][-1]
        try:
            reply = json.loads(call["reply"])
        except ValueError:
            return Parsed("error", note=call["reply"][:200])
        if reply.get("status") in ("not_found", "ambiguous"):
            return Parsed("not_found", note=reply.get("summary", "")[:200])
        if reply.get("status") != "ok":
            return Parsed("error", note=call["reply"][:200])
        refs = []
        for r in reply["results"]:
            if r.get("target_resolution") == "unresolved":
                continue  # a name it could not bind to any node, stored beside the resolved ones
            path, _, qualified = r["qualified_name"].partition("::")
            qualified = re.sub(r":S[0-9a-f]+$", "", qualified)  # tells same-named ones apart
            refs.append(Ref(path, qualified, r.get("line_start") or 0, r["qualified_name"]))
        note = "results omitted" if reply.get("results_omitted") else ""
        return Parsed("ok", refs, note)
