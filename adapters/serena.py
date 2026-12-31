"""Serena: find_referencing_symbols through serena_repl. Runtime truth only (it is LSP-backed)."""
import ast
import json
import re
import shutil

from base import CGB, Adapter, McpServer, Parsed, Ref, TOOLS, reply_text, run

HOME = TOOLS / "serena/2.1.0"
EXE = HOME / "Scripts/serena.exe"
CONFIG = HOME / "Lib/site-packages/serena/resources/serena_config.template.yml"
MARKED = re.compile(r"^\s*>\s*(\d+):(.*)$", re.M)  # line numbers count from 0

# The language servers Serena downloaded in Phase 0 (versions: tools.lock.toml). Each run starts
# from an empty home, so they are copied in; without them Serena would download them again.
DOWNLOADED = CGB / "home/serena/.serena/language_servers/static"
SERVERS = {"python": (), "typescript": ("TypeScriptLanguageServer",),
           "java": ("EclipseJDTLS/vscode-java-1.54.0-923", "EclipseJDTLS/gradle-8.14.2")}
# Serena's documented settings. By default its Java server keeps Maven's files in the user's own
# home folder. Gradle off: the Java key is made with Maven, and petclinic has files for both.
JAVA_SETTINGS = {"java": {"maven_user_settings": str(CGB / "m2/settings.xml"),
                          "gradle_import_enabled": False}}

# Statements that only pass a name on: a reference there is not a use.
JAVA_IMPORT = re.compile(r"^[ \t]*import\s[^;]+;", re.M)
TS_IMPORT = re.compile(r"""^[ \t]*(?:
      import\s[^'"();=]*?from\s*['"][^'"\n]*['"]            # import { a, b } from './c'
    | export\s+(?:type\s+)?\{[^}]*\}(?:\s*from\s*['"][^'"\n]*['"])?   # export { a, b } from './c'
    )""", re.M | re.X)
TOO_LONG = "The answer is too long"
SHORT_FORM = "References without surrounding lines:\n"  # then the same JSON, with line numbers only
NOT_FOUND = "ValueError: No symbol matching"
NOT_ONE = (NOT_FOUND, "ValueError: Found multiple")
COMMENT = ("*", "/*", "//")  # how a line that is only a comment starts (Java, TypeScript)


def python_import_lines(source):
    return [n for node in ast.walk(ast.parse(source)) if isinstance(node, (ast.Import, ast.ImportFrom))
            for n in range(node.lineno, node.end_lineno + 1)]


def import_lines(path, source):
    """The line numbers of the import statements in a file."""
    if path.endswith(".py"):
        return python_import_lines(source)
    text = source.decode("utf-8-sig", "replace").replace("\r\n", "\n")
    lines = []
    for match in (JAVA_IMPORT if path.endswith(".java") else TS_IMPORT).finditer(text):
        first = text.count("\n", 0, match.start()) + 1
        lines += range(first, first + match.group(0).count("\n") + 1)
    return lines


def comment_lines(source):
    """The line numbers of the lines that are only a comment (Java, TypeScript)."""
    text = source.decode("utf-8-sig", "replace")
    return [n for n, line in enumerate(text.splitlines(), 1) if line.strip().startswith(COMMENT)]


def read_reply(text):
    """The JSON of a reply about references: {file: {kind: [reference]}}."""
    return json.loads(text.split(SHORT_FORM, 1)[-1])


class Serena(Adapter):
    name = "serena"
    supports = ("callers",)
    languages = ("python", "typescript", "java")
    command = [EXE]

    def index(self):
        self.prepare_home()
        done = run([*self.command, "project", "create", self.repo, "--language", self.language, "--index"],
                   self.env, self.repo, self.log)
        self.server = McpServer(
            [*self.command, "start-mcp-server", "--project", self.repo, "--enable-web-dashboard", "false",
             "--enable-gui-log-window", "false"], self.env, self.repo, self.work / "server.log")
        self.start_session()
        return {"output": (done["stdout"] + done["stderr"])[-2000:]}

    def prepare_home(self):
        home = self.work.parent / "home/.serena"
        for server in SERVERS[self.language]:
            if (DOWNLOADED / server).exists():
                shutil.copytree(DOWNLOADED / server, home / "language_servers/static" / server)
        if self.language == "java":
            text = CONFIG.read_text(encoding="utf-8")
            empty = "ls_specific_settings: {}"
            if text.count(empty) != 1:
                raise RuntimeError(f"Serena's config template changed: no single `{empty}`")
            home.mkdir(parents=True, exist_ok=True)
            (home / "serena_config.yml").write_text(  # JSON is valid YAML
                text.replace(empty, "ls_specific_settings: " + json.dumps(JAVA_SETTINGS)), encoding="utf-8")

    def start_session(self):
        self.server.start()
        text = reply_text(self.server.call("initial_instructions", {}, 300))
        found = re.search(r"session[ _]id[^A-Za-z0-9]+(?:is\s+)?[`'\"]?([A-Za-z0-9_-]{4,})", text, re.I)
        self.session = found.group(1) if found else ""

    def repl(self, raw, code):
        return self.mcp(raw, "serena_repl", {"code": code, "session": self.session})

    def ask(self, question, symbol):
        if self.server.process is None:  # stopped after a timeout
            self.start_session()
        raw = {"calls": []}
        name_path, path = symbol["qualname"].replace(".", "/"), symbol["path"]
        text = self.repl(raw, f"s.lsp.find_referencing_symbols({name_path!r}, {path!r})")
        if text.startswith(NOT_ONE):
            # Serena numbers overloads (`parse[1]`), and its paths hold unnamed functions that our
            # ids leave out. So look the short name up in the file, and take the symbol on our line.
            look_up = f"s.lsp.find_symbol({symbol['name']!r}, relative_path={path!r}"
            exact = self.holding(self.repl(raw, look_up + ")"), symbol)
            if not exact:  # a generic class is `Node<K, V>`
                exact = self.holding(self.repl(raw, look_up + ", substring_matching=True)"), symbol)
            if exact:
                text = self.repl(raw, f"s.lsp.find_referencing_symbols({exact!r}, {path!r})")
        if text.startswith(TOO_LONG) and SHORT_FORM not in text:  # it gave counts only
            code = raw["calls"][-1]["args"]["code"]
            text = self.repl(raw, code[:-1] + ", max_answer_chars=10_000_000)")
        raw["import_lines"] = self.lines_in(text, import_lines)
        if SHORT_FORM in text:  # no code beside the line numbers, so look the comments up
            raw["comment_lines"] = self.lines_in(text, lambda path, source: comment_lines(source))
        return raw

    @staticmethod
    def holding(listed, symbol):
        """The name path of the listed symbol of this name that holds the asked line."""
        ends = re.compile(r"(?:^|/)" + re.escape(symbol["name"]) + r"(?:<[^/]*>)?(?:\[\d+\])?$")
        try:  # Serena counts lines from 0
            found = [s for s in json.loads(listed) if ends.search(s["name_path"])
                     and s["body_location"]["start_line"] < symbol["line"] <= s["body_location"]["end_line"] + 1]
        except (ValueError, KeyError, TypeError):
            return None
        # Of a class and a member with the class's name, the inner one starts last.
        return max(found, key=lambda s: s["body_location"]["start_line"])["name_path"] if found else None

    def lines_in(self, text, find):
        """{file: find(file, its source)} for the files a reply names."""
        try:
            files = [p.replace("\\", "/") for p in read_reply(text)]
        except ValueError:
            return {}
        lines = {}
        for path in files:
            try:
                lines[path] = find(path, (self.repo / path).read_bytes())
            except (OSError, SyntaxError, ValueError):
                continue
        return lines

    def parse(self, question, symbol, raw):
        # The last answer about references; a look-up that found nothing may have come after it.
        text = [c["reply"] for c in raw["calls"] if "find_symbol(" not in str(c.get("args"))][-1]
        if text.startswith(NOT_FOUND):
            return Parsed("not_found", note=text[:200])
        try:
            reply = read_reply(text)
        except ValueError:
            return Parsed("error", note=text[:200])
        refs, comments = [], 0
        for path, kinds in reply.items():
            path = path.replace("\\", "/")
            imports = set(raw["import_lines"].get(path, ()))
            in_comment = set(raw.get("comment_lines", {}).get(path, ()))
            for entries in kinds.values():
                for entry in entries:
                    marked = MARKED.search(entry.get("content_around_reference", ""))
                    if marked:
                        line, code = int(marked.group(1)) + 1, marked.group(2).strip()
                    elif "reference_line" in entry:  # the short form
                        line, code = entry["reference_line"] + 1, ""
                    else:
                        return Parsed("error", note="a reference without a line: " + str(entry)[:200])
                    if line in imports:  # an import is a reference, not a use
                        continue
                    if line in in_comment or not path.endswith(".py") and code.startswith(COMMENT):
                        comments += 1
                        continue
                    refs.append(Ref(path, "", line, f"{path}:{line} {code}"))
        return Parsed("ok", refs, f"{comments} mentions in comments dropped" if comments else "")
