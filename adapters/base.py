"""Shared by all adapters: where things are, a clean environment, commands and MCP.

An adapter is one class with:
    index(repo_copy)          build the tool's index
    ask(question, symbol)     -> raw: whatever the tool said, unparsed (None: no such query)
    parse(question, symbol, raw) -> Parsed: status and the references it names
A reference is what the tool printed about one symbol; track_a/mapping.py turns it into one of
our node ids.
"""
import json
import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
CGB = Path(os.environ.get("CGB", "D:/cgb-data"))
TOOLS = CGB / "tools"
QUESTIONS = ("callers", "callees", "impact2", "tests")
TIMEOUT = 60  # per query (Phase 2 plan, section 1)


@dataclass(frozen=True)
class Ref:
    """One symbol in a tool's answer, as the tool described it."""
    path: str = ""      # as printed: relative or absolute, "" if the tool gave none
    name: str = ""      # short or qualified, "" for a whole file
    line: int = 0       # 0 if the tool gave none. Definition line or call line
    text: str = ""      # the raw entry, for the unmapped list


@dataclass
class Parsed:
    status: str                                  # ok | not_found | error | unsupported
    refs: list = field(default_factory=list)
    note: str = ""


def environment(tool, home):
    """A throwaway home folder, no API keys, caches on D:."""
    for sub in ("AppData/Roaming", "AppData/Local"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update({
        "HOME": str(home), "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData/Roaming"), "LOCALAPPDATA": str(home / "AppData/Local"),
        "UV_CACHE_DIR": str(CGB / "cache/uv"), "npm_config_cache": str(CGB / "cache/npm"),
        "HF_HOME": str(CGB / "cache/huggingface"),
        "DO_NOT_TRACK": "1", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "NO_COLOR": "1",
    })
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        env.pop(key, None)  # no tool may reach a paid model
    return env


# Exit codes Windows gives a process it stops itself: logging off or shutting down, Ctrl+C.
INTERRUPTED = {0x40010004, 0xC000013A, 0xC000026B}


class Interrupted(BaseException):
    """The run was cut off. Not an answer and not the tool's fault, so nothing is stored."""


def kill_tree(process):
    """npm tools start through a .cmd file, so the real server is a grandchild."""
    if process.poll() is None:
        subprocess.run(["taskkill", "/t", "/f", "/pid", str(process.pid)], capture_output=True)


def run(command, env, cwd, log, timeout=1800, check=True):
    command = [str(c) for c in command]
    started = time.time()
    process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, encoding="utf-8", errors="replace")
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(process)
        process.communicate()
        raise
    if process.returncode in INTERRUPTED:
        raise Interrupted(f"{command[0]} was stopped by Windows ({process.returncode:#x})")
    with open(log, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"$ {subprocess.list2cmdline(command)}\n{out}{err}"
                f"[exit {process.returncode}, {time.time() - started:.1f}s]\n\n")
    if check and process.returncode:
        raise RuntimeError(f"exit {process.returncode}: {command[0]} (see {log})")
    return {"stdout": out, "stderr": err, "exit": process.returncode}


class McpServer:
    """An MCP server over stdio that stays up for many calls."""

    def __init__(self, command, env, cwd, log, timeout=TIMEOUT):
        command = [str(c) for c in command]
        command[0] = shutil.which(command[0]) or command[0]
        self.command, self.env, self.cwd, self.log, self.timeout = command, env, cwd, log, timeout
        self.process = None

    def start(self):
        self.stderr = open(self.log, "a", encoding="utf-8")
        self.process = subprocess.Popen(
            self.command, cwd=self.cwd, env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.stderr, text=True, encoding="utf-8", errors="replace")
        self.lines, self.ident = queue.Queue(), 0

        def read(stream, lines):
            for line in stream:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=read, args=(self.process.stdout, self.lines), daemon=True).start()
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "code-graph-bench", "version": "0"}}, 240)
        self.send({"method": "notifications/initialized"})

    def send(self, message):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.process.stdin.flush()

    def request(self, method, params, timeout=None):
        self.ident += 1
        ident = self.ident
        self.send({"id": ident, "method": method, "params": params})
        deadline = time.monotonic() + (timeout or self.timeout)
        while True:
            try:
                line = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                self.stop()  # a late answer must not be read as the next question's
                raise TimeoutError(f"{method} took more than {timeout or self.timeout}s") from None
            if line is None:
                self.stop()
                raise RuntimeError(f"server exited during {method} (see {self.log})")
            try:
                message = json.loads(line)
            except ValueError:
                continue  # not protocol
            if message.get("id") == ident and "method" not in message:
                return message
            if "id" in message and "method" in message:  # a request from the server
                result = {"roots": []} if message["method"] == "roots/list" else {}
                self.send({"id": message["id"], "result": result})

    def tools(self):
        return self.request("tools/list", {})["result"]["tools"]

    def call(self, tool, arguments, timeout=None):
        """The reply as sent: {"content": [...], "isError": bool} or {"error": {...}}."""
        if self.process is None:
            self.start()
        reply = self.request("tools/call", {"name": tool, "arguments": arguments}, timeout)
        return reply.get("result") or {"error": reply.get("error")}

    def stop(self):
        if self.process is not None:
            kill_tree(self.process)
            self.process.wait()
            self.stderr.close()
            self.process = None


def reply_text(reply):
    return "\n".join(c.get("text", "") for c in reply.get("content", []))


def holds(symbol, line):
    """Is this line inside the symbol asked about? Used to pick among same-named matches."""
    return symbol["start"] - 1 <= line <= symbol["end"]


class Adapter:
    """One tool on one copy of one repository.

    `symbol` is a row of track_a/queries: path, qualname, name, kind, line, start, end.
    `raw` is {"calls": [...]}: every call made for the question and the reply as received."""

    name = ""
    supports = QUESTIONS
    languages = ("python", "typescript", "java")

    @classmethod
    def supports_in(cls, language):
        """A language a tool does not support is "not supported", never 0."""
        return cls.supports if language in cls.languages else ()

    def __init__(self, repo, work, env=None, language="python"):
        self.language = language
        self.repo, self.work = Path(repo), Path(work)
        self.env = env if env is not None else {}
        self.server = None

    @property
    def log(self):
        return self.work / "index.log"

    def index(self):
        raise NotImplementedError

    def ask(self, question, symbol):
        raise NotImplementedError

    def parse(self, question, symbol, raw):
        raise NotImplementedError

    def mcp(self, raw, tool, arguments):
        """One MCP call, remembered in `raw`. Returns the reply's text."""
        reply = self.server.call(tool, arguments)
        text = reply_text(reply)
        entry = {"tool": tool, "args": arguments, "reply": text}
        if reply.get("isError") or "error" in reply:
            entry["failed"] = reply.get("error") or True
        raw["calls"].append(entry)
        return text

    def close(self):
        if self.server is not None:
            self.server.stop()
