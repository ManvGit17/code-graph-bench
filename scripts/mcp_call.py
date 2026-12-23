"""Minimal MCP stdio client (stdlib only): list a server's tools, then call some.

    python scripts/mcp_call.py calls.json -- <server command ...>

calls.json is a list of {"tool": name, "arguments": {...}}. "$FIXTURE" in any string
is replaced by the CGB_FIXTURE environment variable. Everything the server answers
is printed as JSON lines, unparsed, so it can be stored as raw output.
"""
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time

TIMEOUT = 240


def main():
    split = sys.argv.index("--")
    with open(sys.argv[1], encoding="utf-8") as f:
        fixture = os.environ.get("CGB_FIXTURE", "").replace("\\", "/")
        calls = json.loads(f.read().replace("$FIXTURE", fixture))
    command = sys.argv[split + 1:]
    command[0] = shutil.which(command[0]) or command[0]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=sys.stderr, text=True, encoding="utf-8", errors="replace")
    lines = queue.Queue()

    def read():
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()

    def send(message):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        proc.stdin.flush()

    def request(ident, method, params):
        send({"id": ident, "method": method, "params": params})
        deadline = time.monotonic() + TIMEOUT
        while True:
            line = lines.get(timeout=max(1, deadline - time.monotonic()))
            if line is None:
                raise SystemExit(f"server exited during {method}")
            try:
                message = json.loads(line)
            except ValueError:
                print(line.rstrip(), file=sys.stderr)  # not protocol: keep it visible
                continue
            if message.get("id") == ident and "method" not in message:
                return message
            if "id" in message and "method" in message:  # a request from the server
                result = {"roots": []} if message["method"] == "roots/list" else {}
                send({"id": message["id"], "result": result})

    failed = False
    init = request(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "code-graph-bench", "version": "0"}})
    print(json.dumps({"initialize": init.get("result", init)}))
    send({"method": "notifications/initialized"})
    listed = request(2, "tools/list", {})
    tools = listed.get("result", {}).get("tools", [])
    print(json.dumps({"tools": [t["name"] for t in tools]}))
    print(json.dumps({"schemas": {t["name"]: t.get("inputSchema", {}).get("properties", {}) for t in tools
                                  if not calls or t["name"] in {c["tool"] for c in calls}}}))
    session = ""
    for i, call in enumerate(calls):
        arguments = {k: session if v == "$SESSION" else v for k, v in call.get("arguments", {}).items()}
        reply = request(10 + i, "tools/call", {"name": call["tool"], "arguments": arguments})
        if call["tool"] == "initial_instructions":  # Serena hands out a session id here
            found = re.search(r"session[ _]id[^A-Za-z0-9]+(?:is\s+)?[`'\"]?([A-Za-z0-9_-]{4,})", json.dumps(reply), re.I)
            session = found.group(1) if found else ""
        failed |= "error" in reply or reply.get("result", {}).get("isError", False)
        print(json.dumps({"call": call, "reply": reply.get("result", reply.get("error"))}))
    proc.stdin.close()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
