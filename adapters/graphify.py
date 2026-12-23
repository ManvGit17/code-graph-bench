"""Graphify: get_node to name the symbol, get_neighbors for calls, affected for impact.

get_neighbors names a callee without its file. When several nodes share that name, the adapter
asks each of them whether this symbol calls it, as an agent would have to."""
import re

from base import Adapter, McpServer, Parsed, Ref, TOOLS, holds, run

BIN = TOOLS / "graphify/0.9.131/Scripts"
CALLS = ("calls", "indirect_call")
TOKENS = 100000
TEST_DEPTH = 10

NEIGHBOUR = re.compile(r"^\s*(<--|-->) (.+?) \[(\w+)\](?: \[[^\]]*\])? at=(.+?):L(\d+)\s*$")
AFFECTED = re.compile(r"^- (.+?) \[(\w+)\] (.+?):L(\d+)\s*$")
SOURCE = re.compile(r"^\s*Source: (.+?) L(\d+)\s*$", re.M)
EXTERNAL = re.compile(r"^\s*Source:\s*$", re.M)  # a node with no file: a library
FILE_IN_LIST = re.compile(r"^  (\S+\.\w+)\s*$", re.M)
NODE_ID = re.compile(r"^\s*(?:ID|id): (\S+)\s*$", re.M)


def label(symbol):
    if symbol["kind"] == "class":
        return symbol["name"]
    return ("." if symbol["kind"] == "method" else "") + symbol["name"] + "()"


def neighbours(text, arrow):
    """(name, path, line) of the call edges in one direction."""
    found = (NEIGHBOUR.match(line) for line in text.splitlines())
    return [(m.group(2), m.group(4), int(m.group(5))) for m in found
            if m and m.group(1) == arrow and m.group(3) in CALLS]


class Graphify(Adapter):
    name = "graphify"

    def index(self):
        done = run([BIN / "graphify.exe", "update", self.repo], self.env, self.repo, self.log)
        self.server = McpServer([BIN / "graphify-mcp.exe", self.repo / "graphify-out/graph.json"],
                                self.env, self.repo, self.work / "server.log")
        return {"output": (done["stdout"] + done["stderr"])[-2000:]}

    def node(self, raw, symbol):
        """The id of the node for this symbol, or None."""
        text = self.mcp(raw, "get_node", {"label": f"{symbol['path']}::{label(symbol)}"})
        ids = NODE_ID.findall(text)
        if len(ids) == 1 and SOURCE.search(text):
            return ids[0]
        for candidate in ids:
            source = SOURCE.search(self.mcp(raw, "get_node", {"label": candidate}))
            if source and source.group(1) == symbol["path"] and holds(symbol, int(source.group(2))):
                return candidate
        return None

    def around(self, raw, node_id):
        return self.mcp(raw, "get_neighbors", {"node_id": node_id, "token_budget": TOKENS})

    def ask(self, question, symbol):
        raw = {"calls": []}
        raw["node"] = node = self.node(raw, symbol)
        if not node:
            return raw
        if question in ("callers", "callees"):
            text = self.around(raw, node)
            if question == "callees":
                raw["resolved"] = self.resolve(raw, neighbours(text, "-->"))
        else:
            self.mcp(raw, "affected", {"target": node, "relations": list(CALLS),
                                       "depth": 2 if question == "impact2" else TEST_DEPTH})
        return raw

    def candidates(self, raw, name, text):
        """Every node id with this label. A reply over several files shows one id per file,
        so each file is asked again for the rest."""
        ids = NODE_ID.findall(text)
        for path in FILE_IN_LIST.findall(text):
            ids += NODE_ID.findall(self.mcp(raw, "get_node", {"label": f"{path}::{name}"}))
        return list(dict.fromkeys(ids))

    def resolve(self, raw, callees):
        """For each "name@line" callee, the (file, line) of the node it really is,
        or None for one outside the repository."""
        resolved = {}
        for name, path, line in callees:
            text = self.mcp(raw, "get_node", {"label": name})
            ids = NODE_ID.findall(text)
            if len(ids) == 1 and (source := SOURCE.search(text)):
                resolved[f"{name}@{line}"] = [source.group(1), int(source.group(2))]
                continue
            if len(ids) == 1 and EXTERNAL.search(text):
                resolved[f"{name}@{line}"] = None
                continue
            for candidate in self.candidates(raw, name, text):
                calls_in = neighbours(self.around(raw, candidate), "<--")
                if any(p == path and n == line for _, p, n in calls_in):
                    source = SOURCE.search(self.mcp(raw, "get_node", {"label": candidate}))
                    if source:
                        resolved[f"{name}@{line}"] = [source.group(1), int(source.group(2))]
                        break
        return resolved

    def parse(self, question, symbol, raw):
        if not raw["node"]:
            return Parsed("not_found", note=raw["calls"][0]["reply"][:200])
        if question in ("callers", "callees"):
            asked = [c for c in raw["calls"] if c["tool"] == "get_neighbors"
                     and c["args"]["node_id"] == raw["node"]]
            text = asked[0]["reply"]
            if not text.startswith("Neighbors of"):
                return Parsed("error", note=text[:200])
            note = "reply cut at the token budget" if "truncated" in text.lower() else ""
            if question == "callers":
                # `at=` is the call line, in the caller's own file.
                return Parsed("ok", [Ref(path, name, line, f"{name} at={path}:L{line}")
                                     for name, path, line in neighbours(text, "<--")], note)
            refs = []
            for name, path, line in neighbours(text, "-->"):
                key = f"{name}@{line}"
                if key in raw["resolved"] and raw["resolved"][key] is None:
                    continue  # outside the repository: the keys leave those out
                where = raw["resolved"].get(key)
                entry = f"{name} called at {path}:L{line}"
                refs.append(Ref(where[0], name, where[1], entry) if where
                            else Ref(name=name.removeprefix(".").removesuffix("()"), text=entry))
            return Parsed("ok", refs, note)
        text = raw["calls"][-1]["reply"]
        if not text.startswith("Affected nodes"):
            return Parsed("error", note=text[:200])
        found = (AFFECTED.match(line) for line in text.splitlines())
        return Parsed("ok", [Ref(m.group(3), m.group(1), int(m.group(4)), m.group(0))
                             for m in found if m and m.group(2) in CALLS])
