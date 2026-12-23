"""repowise: get_context with include=callers or callees."""
import json

from base import Adapter, McpServer, Parsed, Ref, TOOLS, run

EXE = TOOLS / "repowise/0.64.1/Scripts/repowise.exe"


class Repowise(Adapter):
    name = "repowise"
    supports = ("callers", "callees")  # no symbol query for impact or covering tests

    def index(self):
        # init writes agent settings into the home folder: it gets a throwaway one.
        done = run([EXE, "init", "--yes", "--no-prose", self.repo], self.env, self.repo, self.log)
        self.server = McpServer([EXE, "mcp", self.repo], self.env, self.repo, self.work / "server.log")
        return {"output": (done["stdout"] + done["stderr"])[-2000:]}

    def ask(self, question, symbol):
        raw = {"calls": [], "target": f"{symbol['path']}::{symbol['qualname']}"}
        self.mcp(raw, "get_context", {"targets": [raw["target"]], "include": [question]})
        return raw

    def parse(self, question, symbol, raw):
        call = raw["calls"][-1]
        try:
            card = json.loads(call["reply"])["targets"][raw["target"]]
        except (ValueError, KeyError):
            return Parsed("error", note=call["reply"][:200])
        if card.get("type") != "symbol":  # it falls back to the file's card
            return Parsed("not_found", note=str(card.get("note") or card.get("error"))[:200])
        refs = []
        for entry in card.get(question, []):
            if entry.get("edge_type") != "calls":
                continue  # import entries are mixed into the list
            path, _, qualified = entry["symbol_id"].partition("::")
            if qualified == "__module__":
                qualified = "<module>"
            line = entry.get("call_line") if question == "callers" else entry.get("line")
            refs.append(Ref(path, qualified, line or 0, entry["symbol_id"]))
        return Parsed("ok", refs)
