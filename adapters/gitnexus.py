"""GitNexus: context for direct callers and callees, impact for the rest."""
import json
import re

from base import Adapter, McpServer, Parsed, Ref, TOOLS, holds, run

EXE = TOOLS / "gitnexus/1.6.12/node_modules/.bin/gitnexus.cmd"
TEST_DEPTH = 32
UID = re.compile(r"^(\w+):(.+?\.\w+)(?::(.+?))?(#\d+(?:~.*)?)?$")


def body(text):
    """The JSON at the start of a reply; a hint in prose follows it."""
    try:
        return json.JSONDecoder().raw_decode(text.lstrip())[0]
    except ValueError:
        return {}


def ref(uid):
    match = UID.match(uid)
    if not match:
        return Ref(name=uid, text=uid)
    kind, path, qualified, overload = match.groups()
    # Nested functions carry their position; an anonymous one (`fn@175:58`) is no name at all.
    named = [p for p in (qualified or "").split(".") if not re.fullmatch(r"fn@\d+:\d+", p)]
    at = re.search(r"@(\d+):\d+", named[-1]) if named else None
    line = int(at.group(1)) if at else 0
    qualified = re.sub(r"@\d+:\d+", "", ".".join(named))
    if qualified and overload and path.endswith(".java"):  # `#2~int,String` tells overloads apart
        count, _, types = overload.partition("~")
        qualified += f"{count}({types})" if types else count
    return Ref(path, qualified or path.rsplit("/", 1)[-1], line, uid)


class GitNexus(Adapter):
    name = "gitnexus"

    def index(self):
        command = [EXE, "analyze", "--index-only", self.repo]
        if not (self.repo / ".git").exists():
            command.insert(2, "--skip-git")
        done = run(command, self.env, self.repo, self.log)
        self.server = McpServer([EXE, "mcp"], self.env, self.repo, self.work / "server.log")
        return {"output": (done["stdout"] + done["stderr"])[-2000:]}

    def ask(self, question, symbol):
        raw = {"calls": []}
        repo = str(self.repo)
        found = body(self.mcp(raw, "context", {"name": symbol["name"], "file_path": symbol["path"],
                                               "repo": repo}))
        if found.get("status") == "ambiguous":
            for c in found["candidates"]:
                if c["filePath"] == symbol["path"] and holds(symbol, c["line"]):
                    found = body(self.mcp(raw, "context", {"uid": c["uid"], "repo": repo}))
                    break
        if question in ("impact2", "tests") and found.get("status") == "found":
            self.mcp(raw, "impact", {
                "target": symbol["name"], "target_uid": found["symbol"]["uid"],
                "direction": "upstream", "maxDepth": 2 if question == "impact2" else TEST_DEPTH,
                "includeTests": True, "relationTypes": ["CALLS"], "limit": 10000, "repo": repo})
        return raw

    def parse(self, question, symbol, raw):
        call = raw["calls"][-1]
        reply = body(call["reply"])
        if call["tool"] == "context":
            if reply.get("status") == "ambiguous" or "not found" in str(reply.get("error", "")):
                return Parsed("not_found", note=call["reply"][:200])
            if reply.get("status") != "found":
                return Parsed("error", note=call["reply"][:200])
            side = reply.get("incoming" if question == "callers" else "outgoing", {})
            return Parsed("ok", [ref(e["uid"]) for e in side.get("calls", [])])
        if "byDepth" not in reply:
            return Parsed("error", note=call["reply"][:200])
        return Parsed("ok", [ref(e["id"]) for entries in reply["byDepth"].values() for e in entries])
