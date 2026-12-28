"""The harder tasks: their run order, their prompt, and what is fixed before the first call.

    python track_b/hard_calls.py register       writes hard_run_order.json and hard_preregistration.json, once
    python track_b/hard_calls.py <call_id>      prints the prompt of one call

The prompt is the first pilot's (prompt.md). Only the tool rule of the tool arms is new: the agent
is told to start with its tool. The grader and its thresholds are the first pilot's (grade.py).
"""
import hashlib
import json
import random
import sys
from datetime import date

import make_hard_tasks
import make_tasks

HERE = make_hard_tasks.HERE
ORDER, REGISTERED = HERE / "hard_run_order.json", HERE / "hard_preregistration.json"
FILES = ("hard_tasks_draft.jsonl", "make_hard_tasks.py", "hard_calls.py", "hard_run_order.json", "prompt.md",
         "tools_rule_baseline.txt", "tools_rule_hard_tool.txt", "grade.py")
RULE = {
    "gate": "The baseline arm answers the 5 h3 tasks first. If it passes 4 or 5, the tasks are too easy: stop. "
            "If it passes 3 or fewer, go on, with a new approval for the other arms. "
            "No task is dropped because of its result.",
    "never_pooled": "These tasks are chosen to be hard for text search, which favours graph tools by design. "
                    "They are reported apart from the first 60 tasks.",
}


def load_tasks():
    return [json.loads(line) for line in make_hard_tasks.OUT.read_text(encoding="utf-8").splitlines()]


def make_order(tasks):
    """h3 first (it is indexed), its baseline calls before the other arms; one run of each call."""
    rng = random.Random(make_hard_tasks.SEED + 1)
    calls = []
    for repo in ("h3", "httpx", "click", "hono"):
        batch = [t for t in tasks if t["repo"] == repo]
        rng.shuffle(batch)
        gate = [(t, "baseline") for t in batch] if repo == "h3" else []
        rest = []
        for t in batch:
            arms = [a for a in make_tasks.ARMS if not (gate and a == "baseline")]
            rng.shuffle(arms)
            rest += [(t, a) for a in arms]
        calls += [{"call_id": f"{t['task_id']}.{arm}.r1", "task_id": t["task_id"], "arm": arm, "repeat": 1,
                   "stage": "gate" if (t, arm) in gate else "all arms"} for t, arm in gate + rest]
    return calls


def render(task, arm):
    rule = "tools_rule_baseline.txt" if arm == "baseline" else "tools_rule_hard_tool.txt"
    return (HERE / "prompt.md").read_text(encoding="utf-8").format(
        repo_path=f"{make_tasks.REPO_COPIES}\\{task['repo']}", language=task["language"], symbol=task["symbol"],
        kind=task["kind"], line=task["line"],
        question=make_tasks.QUESTION_TEXT[task["question"]].format(symbol=task["symbol"]),
        tools_rule=(HERE / rule).read_text(encoding="utf-8").strip().format(tool=arm))


def register():
    if REGISTERED.exists():
        sys.exit("already registered; a change after the first call needs a written amendment")
    ORDER.write_text(json.dumps({"calls": make_order(load_tasks())}, indent=1), encoding="utf-8", newline="\n")
    hashes = {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in FILES}
    REGISTERED.write_text(json.dumps({"written": date.today().isoformat(), "before_any_call": True, **RULE,
                                      "files": hashes, "amendments": []}, indent=1), encoding="utf-8", newline="\n")
    print("registered")


if __name__ == "__main__":
    if sys.argv[1] == "register":
        register()
    else:
        call = next(c for c in json.loads(ORDER.read_text(encoding="utf-8"))["calls"] if c["call_id"] == sys.argv[1])
        print(render(next(t for t in load_tasks() if t["task_id"] == call["task_id"]), call["arm"]))
