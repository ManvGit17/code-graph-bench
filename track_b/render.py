"""The text of one call: the fixed prompt with the task filled in. Only the tool rule differs by arm.

    python track_b/render.py <call_id>
"""
import json
import sys
from pathlib import Path

import make_tasks

HERE = Path(__file__).resolve().parent


def render(task, arm):
    rule = "tools_rule_baseline.txt" if arm == "baseline" else "tools_rule_tool.txt"
    tools_rule = (HERE / rule).read_text(encoding="utf-8").strip().format(tool=arm)
    repo_path = f"{make_tasks.REPO_COPIES}\\{task['repo']}"
    question = make_tasks.QUESTION_TEXT[task["question"]].format(symbol=task["symbol"])
    return (HERE / "prompt.md").read_text(encoding="utf-8").format(
        repo_path=repo_path, language=task["language"], symbol=task["symbol"], kind=task["kind"],
        line=task["line"], question=question, tools_rule=tools_rule)


if __name__ == "__main__":
    tasks = {t["task_id"]: t for t in map(json.loads, (HERE / "tasks.jsonl").read_text(encoding="utf-8").splitlines())}
    call = next(c for c in json.loads((HERE / "run_order.json").read_text(encoding="utf-8"))["calls"]
                if c["call_id"] == sys.argv[1])
    print(render(tasks[call["task_id"]], call["arm"]))
