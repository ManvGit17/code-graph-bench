"""Grade every stored reply again after a change to grade.py. No agent is called.

    python track_b/regrade.py <amendment number>

The grades from before are kept once, in <results>/before-amendment-<n>/.
"""
import json
import shutil
import sys
from pathlib import Path

import grade
import store
import truth


def main(number):
    kept = store.OUT / f"before-amendment-{number}"
    kept.mkdir(exist_ok=True)
    tasks = {t["task_id"]: t for t in map(json.loads, (Path(__file__).parent / "tasks.jsonl")
                                          .read_text(encoding="utf-8").splitlines())}
    loaded, changed = {}, 0
    replies = sorted(store.OUT.glob("*.reply.txt"))
    for path in replies:
        call_id = path.name.removesuffix(".reply.txt")
        graded = path.with_name(f"{call_id}.graded.json")
        if not (kept / graded.name).exists():
            shutil.copy2(graded, kept / graded.name)
        old = json.loads(graded.read_text(encoding="utf-8"))
        task = tasks[old["task_id"]]
        if task["repo"] not in loaded:
            loaded[task["repo"]] = truth.load(task["repo"], language=task["language"])
        new = grade.grade(task, old["arm"], path.read_text(encoding="utf-8"), *loaded[task["repo"]])
        new["call_id"] = call_id
        changed += new != old
        graded.write_text(json.dumps(new, indent=1), encoding="utf-8", newline="\n")
    print(f"regraded {len(replies)} replies; {changed} differ from the grades before")


if __name__ == "__main__":
    main(int(sys.argv[1]))
