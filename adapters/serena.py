"""Serena: find_referencing_symbols through serena_repl. Runtime truth only (it is LSP-backed)."""
import ast
import json
import re

from base import Adapter, McpServer, Parsed, Ref, TOOLS, reply_text, run

EXE = TOOLS / "serena/2.1.0/Scripts/serena.exe"
MARKED = re.compile(r"^\s*>\s*(\d+):(.*)$", re.M)  # line numbers count from 0


class Serena(Adapter):
    name = "serena"
    supports = ("callers",)
    languages = ("python",)  # its TypeScript score waits for runtime truth: LSP-backed

    def index(self):
        done = run([EXE, "project", "create", self.repo, "--language", "python", "--index"],
                   self.env, self.repo, self.log)
        self.server = McpServer(
            [EXE, "start-mcp-server", "--project", self.repo, "--enable-web-dashboard", "false",
             "--enable-gui-log-window", "false"], self.env, self.repo, self.work / "server.log")
        self.start_session()
        return {"output": (done["stdout"] + done["stderr"])[-2000:]}

    def start_session(self):
        self.server.start()
        text = reply_text(self.server.call("initial_instructions", {}, 300))
        found = re.search(r"session[ _]id[^A-Za-z0-9]+(?:is\s+)?[`'\"]?([A-Za-z0-9_-]{4,})", text, re.I)
        self.session = found.group(1) if found else ""

    def ask(self, question, symbol):
        if self.server.process is None:  # stopped after a timeout
            self.start_session()
        raw = {"calls": []}
        name_path = symbol["qualname"].replace(".", "/")
        code = f"s.lsp.find_referencing_symbols({name_path!r}, {symbol['path']!r})"
        text = self.mcp(raw, "serena_repl", {"code": code, "session": self.session})
        raw["import_lines"] = self.import_lines(text)
        return raw

    def import_lines(self, text):
        """The lines of import statements in the files a reply names."""
        try:
            files = [p.replace("\\", "/") for p in json.loads(text)]
        except ValueError:
            return {}
        lines = {}
        for path in files:
            try:
                tree = ast.parse((self.repo / path).read_bytes())
            except (OSError, SyntaxError, ValueError):
                continue
            lines[path] = [n for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                           for n in range(node.lineno, node.end_lineno + 1)]
        return lines

    def parse(self, question, symbol, raw):
        text = raw["calls"][-1]["reply"]
        if text.startswith("ValueError: No symbol matching"):
            return Parsed("not_found", note=text[:200])
        try:
            reply = json.loads(text)
        except ValueError:
            return Parsed("error", note=text[:200])
        refs = []
        for path, kinds in reply.items():
            path = path.replace("\\", "/")
            imports = set(raw["import_lines"].get(path, ()))
            for entries in kinds.values():
                for entry in entries:
                    marked = MARKED.search(entry.get("content_around_reference", ""))
                    if not marked:
                        return Parsed("error", note="a reference without a line: " + str(entry)[:200])
                    line = int(marked.group(1)) + 1
                    if line not in imports:  # an import is a reference, not a use
                        refs.append(Ref(path, "", line, f"{path}:{line} {marked.group(2).strip()}"))
        return Parsed("ok", refs)
