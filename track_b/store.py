"""Store one subagent reply as received and grade it.   python track_b/store.py <call_id> < reply.txt

Raw reply: D:\\cgb-data\\track_b\\results\\pilot\\<call_id>.reply.txt; graded: <call_id>.graded.json.
The ANSWER and TOOL CALLS blocks are stored as received; where a report had explanatory prose before them, the prose may be condensed (the first pilot task did this). The grader reads only the two blocks.
"""
import json
import sys
from pathlib import Path

import grade
import make_tasks
import truth

OUT = Path("D:/cgb-data/track_b/results/pilot")
HARD = OUT.parent / "hard"  # the harder tasks are kept apart


def main():
    call_id = sys.argv[1]
    reply = sys.stdin.read()
    here = Path(__file__).parent
    order, tasks = ("hard_run_order.json", "hard_tasks_draft.jsonl") if call_id.startswith("hard-") \
        else ("run_order.json", "tasks.jsonl")
    call = next(c for c in json.loads((here / order).read_text(encoding="utf-8"))["calls"] if c["call_id"] == call_id)
    task = next(t for t in map(json.loads, (here / tasks).read_text(encoding="utf-8").splitlines())
                if t["task_id"] == call["task_id"])
    symbols, keys = truth.load(task["repo"], language=task["language"])
    out = HARD if call_id.startswith("hard-") else OUT
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{call_id}.reply.txt").write_text(reply, encoding="utf-8", newline="\n")
    result = grade.grade(task, call["arm"], reply, symbols, keys)
    result["call_id"] = call_id
    (out / f"{call_id}.graded.json").write_text(json.dumps(result, indent=1), encoding="utf-8", newline="\n")
    shown = {name: {k: v[k] for k in ("success", "precision", "recall", "emitted", "expected")}
             for name, v in result["by_key"].items()}
    print(call_id, result["status"], result["adherence"], shown)


if __name__ == "__main__":
    main()
