"""Grade one reply against the static key. No agent is called here.

A reply ends with an ANSWER block and a TOOL CALLS block (prompt.md). Each ANSWER line is
read as a node id (`path::Qualified.name`) or, for the tests question, a file path. A line that
is not a symbol or file of the repository is an unmatched entry and counts as wrong. The
Track A scoring rules (track_a/score.py: neutral kinds, constructors, modules) decide which
matched entries are neither right nor wrong.

Fixed before the first call (amendment 1 below changed which keys are used):
  success  = recall >= 0.8 and precision >= 0.6 (the TypeScript key misses some calls, so
             precision there is a lower bound; the same threshold is used for both languages)
  no ANSWER block, or an empty one when the key expects something = failure, "no_answer"
  an empty answer when the key expects nothing cannot occur: every task expects 1 or more.

Amendment 1 (2026-12-21, after the first pilot task): Python replies are scored against BOTH the
static and the runtime key, and both are reported, because the static key misses calls made
through a local variable in tests, so correct, more complete answers failed on it. The thresholds
are unchanged. A runtime key with nothing to expect for a task has no recall (success None).

Amendment 2 (2026-12-21, after the callees-09 task, where a codegraph-arm agent reported using a
terminal tool by mistake): any tool outside the arm's allowed set is "forbidden_tool", not only
Bash, subagents, the web and other code-graph tools. Outcomes are still graded; the page counts
forbidden-tool calls apart.

Amendment 3 (2026-12-28, after the h3 callers-33 task): `path::<module>`, which the prompt tells agents
to write for top-level code, was read as an unknown name and counted wrong. It is now matched when the
file exists, so the Track A rule named above decides: neither right nor wrong if the key has that
module-level call, wrong if not. The grades from before are kept (regrade.py).

Tool use is the subagent's own report. Adherence:
  baseline: "ok" if only Read, Grep, Glob are named; else "forbidden_tool"
  a tool arm: "forbidden_tool" if Bash/Agent/web or another code-graph tool is named; "tool_not_used" if
              its own tool is not named; else "ok"
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "track_a")]

import make_tasks  # noqa: E402
import score  # noqa: E402
import truth  # noqa: E402

MIN_RECALL, MIN_PRECISION = 0.8, 0.6
BUILT_IN = ("read", "grep", "glob")
TOOLS = ("graphify", "codegraph", "codebase-memory", "gitnexus", "code-review-graph", "serena", "repowise", "prism")


def block(reply, title):
    """The lines between a line that is exactly `title` and the next line `END`; None if absent."""
    lines = reply.replace("\r", "").split("\n")
    for i in range(len(lines) - 1, -1, -1):  # the last such block is the final answer
        if lines[i].strip() == title:
            found = []
            for line in lines[i + 1:]:
                if line.strip() == "END":
                    return found
                found.append(line)
    return None


def clean(line):
    line = line.strip().strip("`").strip()
    line = re.sub(r"^([-*•]|\d+[.)])\s+", "", line).strip().strip("`")
    line = line.replace("\\", "/")
    return line[2:] if line.startswith("./") else line


def tool_names(reply):
    lines = block(reply, "TOOL CALLS") or []
    return [clean(l).rsplit(":", 1)[0].strip().lower() for l in lines if clean(l)]


def adherence(arm, names):
    """"forbidden_tool" if any tool outside the arm's allowed set was used (amendment 2: the first
    version only caught Bash, subagents, the web and other code-graph tools). Allowed: Read, Grep,
    Glob, and in a tool arm its own tool and ToolSearch (needed to load a deferred tool)."""
    own = "codebase-memory" if arm == "codebase-memory-mcp" else arm
    for n in names:
        tool_name = n.split("__")[-1]
        if arm == "baseline":
            if n not in BUILT_IN:
                return "forbidden_tool"
        elif not (n in BUILT_IN or n == "toolsearch" or (n.startswith("mcp__") and f"__{own}" in n)
                  or (not n.startswith("mcp__") and own in n)):
            return "forbidden_tool"
    if arm == "baseline":
        return "ok"
    return "ok" if any(own in n for n in names if n != "toolsearch") else "tool_not_used"


def score_reply(task, items, symbols, key):
    """precision, recall and success of a reply's items against one key."""
    clone = Path(make_tasks.CORPUS_ROOT) / task["language"] / make_tasks.CORPUS[task["language"]][task["repo"]]
    if task["question"] == "tests":
        exists = {i for i in items if (clone / i).is_file()}  # a file of the repository, in the key or not
        matched = exists
        unmapped = [i for i in items if i not in exists]
        expected = {n.split("::")[0] for n in key.answer("tests", task["symbol"])}
        answer = matched - {task["symbol"].split("::")[0]}
    else:
        known = {s["id"] for s in symbols}
        known |= {i for i in items if i.endswith("::<module>") and (clone / i.split("::")[0]).is_file()}
        matched = [i for i in items if i in known]
        unmapped = [i for i in items if i not in known]
        record = {"question": task["question"], "symbol": task["symbol"], "answer": matched, "unmapped": unmapped}
        answer, expected = score.adjusted(record, key)
    right, emitted = len(answer & expected), len(answer) + len(unmapped)
    precision = right / emitted if emitted else None
    recall = right / len(expected) if expected else None  # a key with nothing to expect has no recall
    ok = None if recall is None else bool(precision is not None and recall >= MIN_RECALL and precision >= MIN_PRECISION)
    return {"success": ok, "precision": precision, "recall": recall, "emitted": emitted, "right": right,
            "expected": len(expected), "unmatched": unmapped}


def grade(task, arm, reply, symbols, keys):
    """One reply scored against each key: Python's static and runtime keys, TypeScript's static key.
    `by_key` holds each key's figures; neither is the headline (amendment 1, preregistration.json)."""
    lines = block(reply, "ANSWER")
    names = tool_names(reply)
    base = {"call_id": None, "task_id": task["task_id"], "arm": arm, "adherence": adherence(arm, names),
            "tool_calls_reported": names}
    if lines is None or not [clean(l) for l in lines if clean(l)]:
        empty = {"success": False, "precision": None, "recall": 0.0, "emitted": 0, "right": 0, "unmatched": []}
        return {**base, "status": "no_answer",
                "by_key": {name: {**empty, "expected": len(make_tasks.expected_for(task, key))}
                           for name, key in keys.items()}}
    items = sorted({clean(l) for l in lines if clean(l)})
    return {**base, "status": "answered",
            "by_key": {name: score_reply(task, items, symbols, key) for name, key in keys.items()}}
