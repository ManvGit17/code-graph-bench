"""CodeGraph: MCP tools callers, callees, impact (docs/adapters/codegraph.md)."""
import re

from base import Adapter, McpServer, Parsed, Ref, TOOLS, holds, run

EXE = TOOLS / "codegraph/1.6.7/node_modules/.bin/codegraph.cmd"
LIMIT = 1000
TEST_DEPTH = 10

HEADER = re.compile(r"^\*\*.+?\*\* \(\w+\) \S+ (.+?):(\d+)\s*$")
ENTRY = re.compile(r"^- (.+?) \((\w+)\) - (.+?):(\d+)(?:, \d+)*(?: \S+ via (\w+))?")
NOT_CALLS = ("import", "reference")
IMPACT_HEADER = re.compile(r'^\*\*Impact: ".*?\((.+?):(\d+)\)" affects')
FILE_BLOCK = re.compile(r"^\*\*(.+\.\w+):\*\*$")


class CodeGraph(Adapter):
    name = "codegraph"

    def index(self):
        done = run([EXE, "init", "-y", self.repo], self.env, self.repo, self.log)
        # The per-question MCP tools are off by default; this documented variable lists them.
        self.env["CODEGRAPH_MCP_TOOLS"] = "callers,callees,impact"
        self.server = McpServer([EXE, "serve", "--mcp", "--no-telemetry"], self.env, self.repo,
                                self.work / "server.log")
        return {"output": done["stdout"][-2000:]}

    def ask(self, question, symbol):
        raw = {"calls": []}
        args = {"symbol": symbol["name"], "file": symbol["path"], "projectPath": str(self.repo)}
        if question in ("callers", "callees"):
            self.mcp(raw, f"codegraph_{question}", dict(args, limit=LIMIT))
        else:
            depth = 2 if question == "impact2" else TEST_DEPTH
            self.mcp(raw, "codegraph_impact", dict(args, depth=depth))
        return raw

    def parse(self, question, symbol, raw):
        call = raw["calls"][-1]
        text = call["reply"]
        if re.match(r'Symbol ".*" not found', text):
            return Parsed("not_found")
        if re.match(r"No \w+ found for", text):
            return Parsed("ok")
        if call.get("failed"):
            return Parsed("error", note=text[:200])
        if call["tool"] == "codegraph_impact":
            return self.parse_impact(question, symbol, text)
        return self.parse_list(symbol, text)

    def parse_list(self, symbol, text):
        """One definition: a flat list. Several same-named ones: a block for each."""
        blocks, current = {None: []}, None
        for line in text.splitlines():
            header = HEADER.match(line)
            if header:
                current = (header.group(1), int(header.group(2)))
                blocks[current] = []
            elif (entry := ENTRY.match(line)):
                name, kind, path, number, via = entry.groups()
                if via not in NOT_CALLS:
                    blocks[current].append(Ref(path, name, int(number), line))
        if len(blocks) == 1:
            if "**" not in text:
                return Parsed("error", note="unreadable reply: " + text[:200])
            return Parsed("ok", blocks[None])
        mine = [refs for key, refs in blocks.items()
                if key and key[0] == symbol["path"] and holds(symbol, key[1])]
        if not mine:
            return Parsed("not_found", note="no definition block for this symbol")
        return Parsed("ok", [r for refs in mine for r in refs])

    def parse_impact(self, question, symbol, text):
        """With several same-named definitions, only the block of the one asked about.
        A file entry is dropped, except in TypeScript for the tests question: most tests are
        unnamed callbacks, so a test file is all the reply can say."""
        keep_files = question == "tests" and self.language == "typescript"
        refs, path, mine = [], None, True
        for line in text.splitlines():
            header = IMPACT_HEADER.match(line)
            if header:
                path = None
                mine = header.group(1) == symbol["path"] and holds(symbol, int(header.group(2)))
                continue
            block = FILE_BLOCK.match(line)
            if block:
                path = block.group(1)
            elif mine and path and line.strip():
                for item in line.split(", "):
                    name, _, number = item.rpartition(":")
                    # A file entry cannot be told apart from an import here, so it is dropped.
                    if number.isdigit() and (keep_files or name != path.rsplit("/", 1)[-1]):
                        refs.append(Ref(path, name, int(number), item))
        if not refs and "**Impact" not in text:
            return Parsed("error", note="unreadable reply: " + text[:200])
        return Parsed("ok", refs)
