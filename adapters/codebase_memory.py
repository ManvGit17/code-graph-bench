"""codebase-memory-mcp: search_graph to name the symbol, then trace_path."""
import json

from base import Adapter, CGB, McpServer, Parsed, Ref, TOOLS, holds, reply_text

EXE = TOOLS / "codebase-memory-mcp/0.13.0/codebase-memory-mcp.exe"
TRACE = {"callers": ("inbound", 1), "callees": ("outbound", 1),
         "impact2": ("inbound", 2), "tests": ("inbound", 15)}
MAXIMA = {"limit": 5000, "max_output_tokens": 1000000}
PAGES = 20


class CodebaseMemory(Adapter):
    name = "codebase-memory-mcp"

    def index(self):
        # Its documented folders; they must be owner-only or it will not start (docs/tools.md).
        self.env["CBM_CACHE_DIR"] = str(CGB / "cbm-private/cache")
        self.env["CBM_RUNTIME_DIR"] = str(CGB / "cbm-private/runtime")
        self.server = McpServer([EXE], self.env, self.repo, self.work / "server.log")
        self.server.start()
        root = self.repo.as_posix()
        # Its cache outlives the work folder: drop an earlier index, so it cannot answer.
        if old := self.find_project(root):
            self.server.call("delete_project", {"project": old}, 600)
        indexed = reply_text(self.server.call("index_repository", {"repo_path": root}, 1800))
        self.project = self.find_project(root)
        if not self.project:
            raise RuntimeError("not listed after indexing: " + indexed[:500])
        return {"output": indexed[:2000]}

    def find_project(self, root):
        listed = reply_text(self.server.call("list_projects", {"format": "json", "limit": 1000}))
        return next((p["name"] for p in json.loads(listed)["projects"]
                     if p["root_path"].replace("\\", "/").lower() == root.lower()), None)

    def ask(self, question, symbol):
        raw = {"calls": [], "project": self.project}
        found = self.mcp(raw, "search_graph", {
            "project": self.project, "name_pattern": f"^{symbol['name']}$",
            "format": "json", "limit": 1000, "max_output_tokens": 1000000})
        qualified = self.pick(symbol, found)
        if qualified:
            direction, depth = TRACE[question]
            args = {"project": self.project, "function_name": qualified, "direction": direction,
                    "depth": depth, "include_tests": True, "format": "json", **MAXIMA}
            for _ in range(PAGES):
                page = json.loads(self.mcp(raw, "trace_path", args))
                cursor = page.get("next_cursor") or page.get("next")
                if not cursor:
                    break
                args = dict(args, cursor=cursor)
        return raw

    @staticmethod
    def pick(symbol, found):
        """The qualified name of the search hit in the same file and line range."""
        reply = json.loads(found)
        for group in reply.get("groups", []):
            if group.get("file") != symbol["path"]:
                continue
            for row in group["rows"]:
                entry = dict(zip(reply["cols"], row))
                if holds(symbol, int(str(entry["lines"]).split("-")[0])):
                    return f"{group['qn_prefix']}.{entry['name']}"
        return None

    def parse(self, question, symbol, raw):
        traces = [c for c in raw["calls"] if c["tool"] == "trace_path"]
        if not traces:
            return Parsed("not_found", note="search_graph has no such symbol")
        refs, prefix = [], raw["project"] + "."
        for call in traces:
            reply = json.loads(call["reply"])
            if reply.get("error") == "function not found" or reply.get("status") == "ambiguous":
                return Parsed("not_found", note=call["reply"][:200])
            table = reply.get("callees" if question == "callees" else "callers")
            if table is None:
                return Parsed("error", note=call["reply"][:200])
            for group in table.get("groups", []):
                for row in group["rows"]:
                    name = dict(zip(table["cols"], row))["name"]
                    qualified = f"{group['qn_prefix']}.{name}" if group.get("qn_prefix") else name
                    if not qualified.startswith(prefix):
                        continue  # outside the repository (builtins.str): the keys leave those out
                    if name == "__file__":  # code outside any function: `src.a.Lib.java.__file__`
                        folder, _, extension = group["qn_prefix"].removeprefix(prefix).rpartition(".")
                        refs.append(Ref(f"{folder.replace('.', '/')}.{extension}", "<module>", text=qualified))
                        continue
                    refs.append(Ref(name=qualified.removeprefix(prefix), text=qualified))
        return Parsed("ok", refs)
