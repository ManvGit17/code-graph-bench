"""A small Language Server Protocol client: enough to ask a server for definitions and call
hierarchy. Shared by the Python (pyright), TypeScript and Java static truth.

LSP is JSON-RPC over stdin/stdout, each message preceded by a Content-Length header.
We send one request at a time and wait for its answer.
"""
import json
import queue
import subprocess
import threading
import time
from pathlib import Path


class LspError(RuntimeError):
    pass


class LanguageServer:
    def __init__(self, command, root, settings, timeout=600, options=None, configuration=None,
                 workspace=None):
        self.root = Path(root).resolve()
        self.settings = settings  # answers to workspace/configuration, keyed by section
        self.timeout = timeout
        self.next_id = 0
        self.inbox = queue.Queue()
        self.process = subprocess.Popen(
            command, cwd=self.root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL)
        threading.Thread(target=self._read, daemon=True).start()
        uri = self.root.as_uri()
        self.notifications = []  # messages the server sends on its own
        extra = {"initializationOptions": options} if options else {}
        self.request("initialize", {
            "processId": None,
            "rootUri": uri,
            "workspaceFolders": [{"uri": uri, "name": self.root.name}],
            "capabilities": {
                "workspace": {"configuration": True, "workspaceFolders": True, **(workspace or {})},
                "textDocument": {"callHierarchy": {"dynamicRegistration": False}},
            },
            **extra,
        })
        self.notify("initialized", {})
        # JDT LS reads its settings from here too: an empty object would reset them.
        self.notify("workspace/didChangeConfiguration", {"settings": configuration or {}})

    def _read(self):
        stream = self.process.stdout
        while True:
            length = 0
            while True:
                line = stream.readline()
                if not line:
                    self.inbox.put(None)  # server gone
                    return
                if line == b"\r\n":
                    break
                name, _, value = line.decode("ascii").partition(":")
                if name.lower() == "content-length":
                    length = int(value)
            self.inbox.put(json.loads(stream.read(length)))

    def _send(self, message):
        body = json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8")
        self.process.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        self.process.stdin.flush()

    def notify(self, method, params):
        self._send({"method": method, "params": params})

    def request(self, method, params):
        self.next_id += 1
        wanted = self.next_id
        self._send({"id": wanted, "method": method, "params": params})
        while True:
            try:
                message = self.inbox.get(timeout=self.timeout)
            except queue.Empty:
                raise LspError(f"no answer to {method} in {self.timeout}s") from None
            if message is None:
                raise LspError(f"language server exited during {method}")
            if "method" in message:
                self._incoming(message)
            elif message.get("id") == wanted:
                if "error" in message:
                    raise LspError(f"{method}: {message['error']}")
                return message.get("result")

    def _incoming(self, message):
        if "id" in message:  # the server is asking us something
            self._answer(message)
        else:
            self.notifications.append(message)

    def wait_for(self, wanted, timeout):
        """Read until the server sends a notification for which wanted(message) is true."""
        deadline = time.monotonic() + timeout
        seen = 0
        while True:
            for message in self.notifications[seen:]:
                if wanted(message):
                    return message
            seen = len(self.notifications)
            left = deadline - time.monotonic()
            if left <= 0:
                raise LspError(f"no awaited notification in {timeout}s")
            try:
                message = self.inbox.get(timeout=left)
            except queue.Empty:
                continue
            if message is None:
                raise LspError("language server exited while we waited")
            if "method" in message:
                self._incoming(message)

    def _answer(self, message):
        result = None
        if message["method"] == "workspace/configuration":
            result = [self.settings.get(item.get("section"), {})
                      for item in message["params"]["items"]]
        self._send({"id": message["id"], "result": result})

    def open(self, path, language="python"):
        path = Path(path)
        self.notify("textDocument/didOpen", {"textDocument": {
            "uri": path.as_uri(), "languageId": language, "version": 1,
            "text": path.read_text(encoding="utf-8-sig", errors="replace")}})

    def close(self):
        try:
            self.request("shutdown", None)
            self.notify("exit", None)
            self.process.wait(timeout=30)
        except (LspError, OSError, subprocess.TimeoutExpired):
            self.process.kill()
