"""repowise: get_context with include=callers or callees.

A name with several Java overloads is answered for one of them, and the reply lists the exact ids
of others (`Lib.java::Lib::over#1(int)`). The adapter then asks for the overload it wants by id."""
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
        reply = self.mcp(raw, "get_context", {"targets": [raw["target"]], "include": [question]})
        others = self.card(reply, raw["target"]).get("docs", {}).get("candidates", [])
        if symbol["path"].endswith(".java") and symbol["symbol"].endswith(")") and others:
            for target in self.overload_ids(symbol, [c["symbol_id"] for c in others]):
                reply = self.mcp(raw, "get_context", {"targets": [target], "include": [question]})
                card = self.card(reply, target)
                if card.get("type") == "symbol" and "candidates" not in card.get("docs", {}):
                    raw["target"] = target
                    return raw
            raw["wrong_overload"] = True
        return raw

    @staticmethod
    def card(reply, target):
        try:
            return json.loads(reply)["targets"][target]
        except (ValueError, KeyError):
            return {}

    @staticmethod
    def overload_ids(symbol, listed):
        """Ways repowise may write this overload: count and types, the count alone when that is
        enough, or the plain name when the class has no other. It writes `Supplier<T[]>` as `Supplier[]`, so listed ids also match without `[]`."""
        types = symbol["symbol"][symbol["symbol"].index("(") + 1:-1]
        owner, name = symbol["qualname"].split(".")[-2:]
        plain = f"{symbol['path']}::{owner}::{name}"
        count = f"{plain}#{len(types.split(',')) if types else 0}"
        exact = [f"{count}({types})", count, plain]
        return exact + [i for i in listed if i not in exact
                        and i.replace("[]", "") == exact[0].replace("[]", "")]

    def parse(self, question, symbol, raw):
        if raw.get("wrong_overload"):
            return Parsed("not_found", note="no definition for this overload")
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
